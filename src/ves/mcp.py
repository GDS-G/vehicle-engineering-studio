"""Trusted local stdio only. The client inherits the current OS user's project access."""

import os
from pathlib import Path
from typing import Any
from uuid import UUID

from mcp.server.fastmcp import FastMCP

from ves.assembly import Finding
from ves.capabilities import capabilities
from ves.contracts import Command, CommandResult, CreateProject, Snapshot
from ves.service import ProjectService


def create_server(root: Path | None = None) -> FastMCP:
    service = ProjectService(root or Path(os.environ.get("VES_DATA_DIR", "Build/projects")))
    server = FastMCP("Vehicle Engineering Studio")

    @server.tool()
    def list_capabilities() -> dict[str, Any]:
        """List actual available operations, versions, units and missing milestone gates."""
        return capabilities()

    @server.tool()
    def create_project(name: str, creation_key: str) -> Snapshot:
        """Create draft project; same creation key/input replays revision zero safely."""
        return service.create_project(CreateProject(name=name, creation_key=creation_key))

    @server.tool()
    def get_project(project_id: str, revision: int | None = None) -> Snapshot:
        """Read current or historical revision. Does not generate or approve assets."""
        return service.get_project(UUID(project_id), revision)

    @server.tool()
    def submit_command(command: Command) -> CommandResult:
        """Edit the draft spec, checkpoint or assembly; needs base revision and unique replay key.

        Units are mm, kg and rad. Assembly operations need schema_version 1.1.

        Rejects stale writes. No vehicle generation, source upload, approval or shell access.
        """
        return service.submit(command)

    @server.tool()
    def inspect_assembly(project_id: str, revision: int | None = None) -> list[Finding]:
        """Report rest-pose socket gaps, misalignment and open sockets. Not a solid fit check."""
        return service.inspect(UUID(project_id), revision)

    return server


def main():
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
