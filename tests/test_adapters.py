import asyncio
import json
import os
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ves.api import create_app
from ves.capabilities import capabilities
from ves.contracts import MAX_REQUEST_BYTES, contract_schema
from ves.service import ProjectService

TOKEN = "local-test-token-0123456789abcdef0123456789"


def job_request(project_id, base, key="job", **params):
    return {
        "project_id": project_id,
        "base_revision": base,
        "idempotency_key": key,
        "job_type": "mock",
        "params": params,
    }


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


def test_rest_jobs_graph_and_rollback(client):
    pid = client.post("/v1/projects", json={"name": "Jobs", "creation_key": "j"}).json()[
        "project_id"
    ]
    url = f"/v1/projects/{pid}/jobs"

    def finish(job_id):
        for _ in range(400):
            job = client.get(f"/v1/jobs/{job_id}").json()
            if job["status"] not in ("queued", "running"):
                return job
            time.sleep(0.05)
        raise AssertionError(job)

    request = job_request(pid, 0, checkpoint_label="From REST job")
    accepted = client.post(url, json=request)
    assert accepted.status_code == 202
    done = finish(accepted.json()["job_id"])
    assert done["status"] == "succeeded" and done["new_revision"] == 1
    assert client.post(url, json=request).json()["replayed"]
    assert client.post(url, json=job_request(pid, 0, "stale")).status_code == 409
    assert client.post(url, json={**request, "job_type": "shell"}).status_code == 409
    unknown = {**job_request(pid, 1, "unknown"), "job_type": "shell"}
    assert client.post(url, json=unknown).json()["error"]["code"] == "unsupported_job"

    slow = client.post(url, json=job_request(pid, 1, "slow", seconds=60)).json()
    assert client.post(f"/v1/jobs/{slow['job_id']}/cancel").status_code == 200
    assert finish(slow["job_id"])["status"] == "cancelled"
    assert len(client.get(url).json()) == 2

    rollback = {
        "schema_version": "1.2",
        "project_id": pid,
        "base_revision": 1,
        "idempotency_key": "back",
        "operation": "rollback",
        "args": {"revision": 0},
    }
    assert client.post(f"/v1/projects/{pid}/commands", json=rollback).json()["new_revision"] == 2
    revisions = client.get(f"/v1/projects/{pid}/revisions?limit=2").json()
    assert [(r["revision"], r["operation"]) for r in revisions] == [
        (2, "rollback"),
        (1, "create_checkpoint"),
    ]
    assert all(r["created_at"] for r in revisions)
    older = client.get(f"/v1/projects/{pid}/revisions?before=1").json()
    assert [r["operation"] for r in older] == ["create_project"]
    assert client.get("/v1/projects").json() == [{"project_id": pid, "name": "Jobs", "revision": 2}]
    assert client.get(f"/v1/projects?after={pid}").json() == []
    graph = client.get(f"/v1/projects/{pid}/graph").json()
    assert graph == {"revision": 2, "order": [], "dirty": [], "missing_outputs": []}
    assert client.get(f"/v1/jobs/{pid}").status_code == 404


def test_api_typed_schema_and_no_unimplemented_generation(client):
    assert client.get("/v1/openapi.json").json()["openapi"].startswith("3.")
    assert client.get("/v1/projects/not-a-uuid/snapshot").status_code == 422
    assert "vehicle_generation" in client.get("/v1/capabilities").json()["unavailable"]
    assert "run_python" not in capabilities()["operations"]
    commands = " ".join(c["command"] for c in capabilities()["separate_commands"])
    assert "ves.cad " in commands and "ves.mesh " in commands
    assert "Command" in contract_schema()["contracts"]


def test_invalid_numbers_and_text_are_422(client):
    pid = client.post("/v1/projects", json={"name": "Bad", "creation_key": "b"}).json()[
        "project_id"
    ]
    command = {
        "project_id": pid,
        "base_revision": 0,
        "idempotency_key": "one",
        "operation": "create_checkpoint",
        "args": {"label": "A"},
    }
    commands, jobs = f"/v1/projects/{pid}/commands", f"/v1/projects/{pid}/jobs"
    nan, surrogate = float("nan"), "\ud800"
    for url, body in (
        (commands, {**command, "base_revision": nan}),
        (commands, {**command, "base_revision": float("inf")}),
        (commands, {**command, "args": {"label": surrogate}}),
        (commands, {**command, surrogate: 1}),
        ("/v1/projects", {"name": surrogate, "creation_key": "c"}),
        (jobs, job_request(pid, 0, seconds=nan)),
        (jobs, job_request(pid, 0, text=surrogate)),
    ):
        response = client.post(url, content=json.dumps(body))
        assert response.status_code == 422, response.text
        assert response.json()["detail"][0]["msg"]
    for query in ("projects?limit=0", "projects?limit=501", "projects?after=x"):
        assert client.get(f"/v1/{query}").status_code == 422
    for query in ("limit=501", "before=-1", "before=99999999999999999999"):
        assert client.get(f"/v1/projects/{pid}/revisions?{query}").status_code == 422
    for route in ("snapshot", "findings", "graph"):
        url = f"/v1/projects/{pid}/{route}?revision=99999999999999999999"
        assert client.get(url).status_code == 422
    assert client.get(f"/v1/projects/{pid}/snapshot").json()["revision"] == 0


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
    pid = snapshot["project_id"]
    assert json.loads(run("graph-status", pid).stdout)["dirty"] == []
    file = tmp_path / "job.json"
    file.write_text(json.dumps(job_request(pid, 0, checkpoint_label="CLI")), "utf-8")
    job = json.loads(run("submit-job", str(file)).stdout)
    assert job["status"] == "queued"
    assert json.loads(run("run-jobs").stdout) == {"status": "idle"}
    assert json.loads(run("get-job", job["job_id"]).stdout)["new_revision"] == 1
    assert json.loads(run("cancel-job", job["job_id"]).stdout)["status"] == "succeeded"
    assert len(json.loads(run("list-jobs", pid).stdout)["jobs"]) == 1
    listed = {"project_id": pid, "name": "CLI fixture", "revision": 1}
    assert json.loads(run("list-projects").stdout) == {"projects": [listed]}
    assert json.loads(run("list-projects", "--after", pid).stdout) == {"projects": []}
    revisions = json.loads(run("list-revisions", pid, "--before", "1").stdout)["revisions"]
    assert [r["operation"] for r in revisions] == ["create_project"]
    huge = run("get-project", pid, "--revision", "99999999999999999999")
    assert json.loads(huge.stderr)["error"]["code"] == "out_of_range"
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
                    "list_projects",
                    "list_revisions",
                    "submit_command",
                    "inspect_assembly",
                    "get_graph_status",
                    "submit_job",
                    "get_job",
                    "list_jobs",
                    "cancel_job",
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
                projects = await session.call_tool("list_projects", {})
                assert projects.structuredContent["result"] == [
                    {"project_id": pid, "name": "MCP fixture", "revision": 1}
                ]
                revisions = await session.call_tool("list_revisions", {"project_id": pid})
                assert [r["revision"] for r in revisions.structuredContent["result"]] == [1, 0]
                findings = await session.call_tool("inspect_assembly", {"project_id": pid})
                assert not findings.isError and findings.structuredContent == {"result": []}
                graph = await session.call_tool("get_graph_status", {"project_id": pid})
                assert graph.structuredContent == {
                    "revision": 1,
                    "order": [],
                    "dirty": [],
                    "missing_outputs": [],
                }
                request = job_request(pid, 1, checkpoint_label="From MCP job")
                job = (
                    await session.call_tool("submit_job", {"request": request})
                ).structuredContent
                while job["status"] in ("queued", "running"):
                    await asyncio.sleep(0.1)
                    job = (
                        await session.call_tool("get_job", {"job_id": job["job_id"]})
                    ).structuredContent
                assert job["status"] == "succeeded" and job["new_revision"] == 2
                again = await session.call_tool("cancel_job", {"job_id": job["job_id"]})
                assert again.structuredContent["status"] == "succeeded"
                listed = await session.call_tool("list_jobs", {"project_id": pid})
                assert len(listed.structuredContent["result"]) == 1
                return pid

    pid = asyncio.run(asyncio.wait_for(check(), timeout=30))
    assert ProjectService(tmp_path).get_project(pid).revision == 2
