import asyncio
import json
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ves.api import create_app
from ves.capabilities import capabilities
from ves.contracts import MAX_REQUEST_BYTES, contract_schema
from ves.service import ProjectService

TOKEN = "local-test-token-0123456789abcdef0123456789"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "projects", TOKEN)) as client:
        client.headers["Authorization"] = f"Bearer {TOKEN}"
        yield client


def test_api_auth_and_required_token(tmp_path):
    with pytest.raises(ValueError):
        create_app(tmp_path, "short")
    with TestClient(create_app(tmp_path, TOKEN)) as client:
        assert client.get("/v1/capabilities").status_code == 403
        assert (
            client.get("/v1/capabilities", headers={"Authorization": "Bearer wrong"}).status_code
            == 403
        )
        assert client.get("/docs").status_code == 404


def test_rest_create_submit_replay_and_stale(client):
    created = client.post("/v1/projects", json={"name": "API fixture", "creation_key": "api"})
    assert created.status_code == 200
    pid = created.json()["project_id"]
    command = {
        "schema_version": "1.0",
        "project_id": pid,
        "base_revision": 0,
        "idempotency_key": "one",
        "operation": "create_checkpoint",
        "args": {"label": "A"},
    }
    url = f"/v1/projects/{pid}/commands"
    assert client.post(url, json=command).json()["new_revision"] == 1
    assert client.post(url, json=command).json()["replayed"]
    command["idempotency_key"] = "two"
    assert client.post(url, json=command).status_code == 409
    old = client.get(f"/v1/projects/{pid}/snapshot?revision=0").json()
    assert old["revision"] == 0 and old["checkpoints"] == []
    command["project_id"] = "00000000-0000-0000-0000-000000000000"
    assert client.post(url, json=command).status_code == 422


def test_api_typed_schema_and_no_unimplemented_generation(client):
    assert client.get("/v1/openapi.json").json()["openapi"].startswith("3.")
    assert client.get("/v1/projects/not-a-uuid/snapshot").status_code == 422
    assert "vehicle_generation" in client.get("/v1/capabilities").json()["unavailable"]
    assert "run_python" not in capabilities()["operations"]
    assert "Command" in contract_schema()["contracts"]


def test_request_limit_applies_before_json_parse(client):
    assert client.post("/v1/projects", content=b"x" * (MAX_REQUEST_BYTES + 1)).status_code == 413


def test_cli_create_read_and_json_errors(tmp_path):
    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "ves.cli", "--data-dir", str(tmp_path), *args],
            text=True,
            capture_output=True,
            timeout=20,
        )

    created = run("create-project", "--name", "CLI fixture", "--key", "cli")
    assert created.returncode == 0, created.stderr
    snapshot = json.loads(created.stdout)
    assert json.loads(run("get-project", snapshot["project_id"]).stdout) == snapshot
    assert json.loads(run("inspect", snapshot["project_id"]).stdout) == {"findings": []}
    failure = run("get-project", "00000000-0000-0000-0000-000000000000")
    assert failure.returncode == 1 and json.loads(failure.stderr)["error"]["code"] == "not_found"


def test_real_local_mcp_stdio_uses_same_store(tmp_path):
    async def check():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "ves.cli", "--data-dir", str(tmp_path), "mcp"],
            env=dict(os.environ),
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert all(t.outputSchema is not None for t in tools.tools)
                assert {t.name for t in tools.tools} == {
                    "list_capabilities",
                    "create_project",
                    "get_project",
                    "submit_command",
                    "inspect_assembly",
                }
                created = await session.call_tool(
                    "create_project", {"name": "MCP fixture", "creation_key": "mcp-fixture"}
                )
                assert not created.isError
                snapshot = created.structuredContent
                assert snapshot is not None
                pid = snapshot["project_id"]
                command = {
                    "project_id": pid,
                    "base_revision": 0,
                    "idempotency_key": "mcp-one",
                    "operation": "create_checkpoint",
                    "args": {"label": "MCP checkpoint"},
                }
                result = await session.call_tool("submit_command", {"command": command})
                assert not result.isError and result.structuredContent["new_revision"] == 1
                repeated = await session.call_tool("submit_command", {"command": command})
                assert repeated.structuredContent["replayed"]
                findings = await session.call_tool("inspect_assembly", {"project_id": pid})
                assert not findings.isError and findings.structuredContent == {"result": []}
                return pid

    pid = asyncio.run(asyncio.wait_for(check(), timeout=30))
    assert ProjectService(tmp_path).get_project(pid).revision == 1
