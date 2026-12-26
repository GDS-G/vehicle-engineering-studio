import asyncio
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import time
import zlib
from urllib.parse import quote
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp.exceptions import ToolError
from PIL import Image

from ves.api import FileReply, create_app
from ves.capabilities import capabilities
from ves.contracts import MAX_REQUEST_BYTES, Job, VehicleCheck, contract_schema
from ves.mcp import brief, create_server, lacking, pixels
from ves.service import ArtifactStore, CheckedFile, DomainError, ProjectService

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


def test_rest_lists_and_deletes_kept_files(client):
    pid = client.post("/v1/projects", json={"name": "Kept", "creation_key": "k"}).json()[
        "project_id"
    ]
    url = f"/v1/projects/{pid}/jobs"
    job = client.post(url, json=job_request(pid, 0, fail=True)).json()["job_id"]
    deadline = time.monotonic() + 60
    while not (listed := client.get("/v1/kept-files").json())["jobs"]:
        assert time.monotonic() < deadline
        time.sleep(0.1)
    (entry,) = listed["jobs"]
    assert (entry["job_id"], entry["project_name"], entry["status"]) == (job, "Kept", "failed")
    assert listed["total_jobs"] == 1 and listed["total_bytes"] == entry["size_bytes"] > 0
    assert client.get("/v1/kept-files?limit=0").status_code == 422

    kept = f"/v1/jobs/{job}/kept-files"
    refused = client.delete(kept, headers={"Authorization": "Bearer wrong"})
    assert refused.status_code == 403 and client.get("/v1/kept-files").json() == listed
    for _ in range(2):
        gone = client.delete(kept)
        assert gone.status_code == 200
        assert gone.json() == {"job_id": job, "left_bytes": 0, "delete_pending": False}
    assert client.get("/v1/kept-files").json() == {"jobs": [], "total_jobs": 0, "total_bytes": 0}
    assert client.get(f"/v1/jobs/{job}").json()["status"] == "failed"

    slow = client.post(url, json=job_request(pid, 0, "slow", seconds=60)).json()["job_id"]
    active = client.delete(f"/v1/jobs/{slow}/kept-files")
    assert active.status_code == 409 and active.json()["error"]["code"] == "job_active"
    client.post(f"/v1/jobs/{slow}/cancel")


@pytest.fixture
def job_files(client):
    """Two finished jobs with different text in a file of the same name."""
    pid = client.post("/v1/projects", json={"name": "Files", "creation_key": "f"}).json()[
        "project_id"
    ]
    jobs = []
    for text in ("first", "second"):
        request = job_request(pid, 0, text, text=text)
        job = client.post(f"/v1/projects/{pid}/jobs", json=request).json()
        for _ in range(400):
            job = client.get(f"/v1/jobs/{job['job_id']}").json()
            if job["status"] not in ("queued", "running"):
                break
            time.sleep(0.05)
        assert job["status"] == "succeeded", job
        jobs.append(job)
    return jobs


def file_url(job, name="mock.txt"):
    return f"/v1/jobs/{job['job_id']}/artifacts/{name}"


def test_rest_downloads_a_job_file(client, job_files):
    for job, text in zip(job_files, (b"first", b"second"), strict=True):
        reply = client.get(file_url(job))
        assert (reply.status_code, reply.content) == (200, text)
        assert reply.headers["content-type"] == "application/octet-stream"
        assert reply.headers["content-disposition"] == "attachment; filename*=UTF-8''mock.txt"
        assert reply.headers["x-content-type-options"] == "nosniff"
        assert client.post(file_url(job)).status_code == 405


def test_job_files_need_the_token(client, job_files):
    url = file_url(job_files[0])
    for value in ("Bearer wrong", "", f"Basic {TOKEN}"):
        reply = client.get(url, headers={"Authorization": value})
        assert reply.status_code == 403 and b"first" not in reply.content
    del client.headers["Authorization"]
    assert client.get(url).status_code == 403


def test_only_files_listed_on_the_job_are_served(client, job_files, tmp_path):
    first, second = job_files
    digest = second["artifacts"][0]["artifact_id"]
    (tmp_path / "projects" / "secret.txt").write_text("secret")
    names = (
        "other.txt", "MOCK.TXT", "mock.txt%00", "%2e%2e", "%2e%2e%2fsecret.txt",
        "..%5c..%5csecret.txt", "%2Fetc%2Fpasswd", "mock.txt%2f..%2f..%2f..%2fsecret.txt",
        digest, digest.removeprefix("sha256:"), "C:%5csecret.txt", "%252e%252e%252fsecret.txt",
    )  # fmt: skip
    for name in names:
        reply = client.get(file_url(first, name))
        assert reply.status_code == 404, name
        assert b"secret" not in reply.content and b"second" not in reply.content, name
    unknown = {"job_id": "00000000-0000-0000-0000-000000000000"}
    assert client.get(file_url(unknown)).json()["error"]["code"] == "not_found"
    assert client.get(file_url({"job_id": "not-a-uuid"})).status_code == 422


def test_a_damaged_or_lost_job_file_is_an_error(client, job_files, tmp_path):
    job = job_files[0]
    path = tmp_path / "projects" / "artifacts" / job["artifacts"][0]["artifact_id"][7:]
    for damaged in (b"First", b"firs", b""):
        path.write_bytes(damaged)
        reply = client.get(file_url(job))
        assert (reply.status_code, reply.json()["error"]["code"]) == (409, "artifact_corrupt")
    path.write_bytes(b"x" * (ProjectService(tmp_path / "projects").artifacts.MAX + 1))
    reply = client.get(file_url(job))
    assert (reply.status_code, reply.json()["error"]["code"]) == (422, "artifact_limit")
    path.unlink()
    reply = client.get(file_url(job))
    assert (reply.status_code, reply.json()["error"]["code"]) == (404, "artifact_missing")
    path.mkdir()  # Reading a folder is an OSError on every system.
    reply = client.get(file_url(job))
    assert (reply.status_code, reply.json()["error"]["code"]) == (503, "store_error")
    assert client.get(file_url(job_files[1])).content == b"second"


@pytest.mark.parametrize("ending", ["complete", "client leaves", "file changes", "send fails"])
def test_a_reply_always_closes_its_file(tmp_path, ending):
    store = ArtifactStore(tmp_path)
    data = os.urandom(5 * CheckedFile.BLOCK)
    artifact = store.put(data)
    file, sent = store.open(artifact.artifact_id), []

    async def receive():
        if ending != "client leaves":
            await asyncio.sleep(60)
        while len(sent) < 2:
            await asyncio.sleep(0.01)
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        if len(sent) == 2 and ending == "client leaves":
            await asyncio.sleep(60)  # A stalled client: the server cannot send more.
        if len(sent) == 2 and ending == "send fails":
            raise RuntimeError("broken")
        if len(sent) == 2 and ending == "file changes":
            with (tmp_path / artifact.sha256).open("r+b") as stream:
                stream.seek(3 * CheckedFile.BLOCK)
                stream.write(b"changed")

    async def run():
        scope = {"type": "http", "asgi": {"spec_version": "2.3"}}
        await asyncio.wait_for(FileReply(file, {})(scope, receive, send), 30)

    if ending in ("complete", "client leaves"):
        asyncio.run(run())
    else:
        with pytest.raises((ExceptionGroup, RuntimeError, DomainError)):
            asyncio.run(run())
    assert file.stream.closed
    (tmp_path / artifact.sha256).unlink()  # Windows refuses this while the file is open.
    body = b"".join(m.get("body", b"") for m in sent)
    assert body == data[: len(body)]
    assert (len(body) == len(data)) == (ending == "complete")
    assert dict(sent[0]["headers"])[b"content-length"] == str(len(data)).encode()


def test_an_unusual_file_name_cannot_change_the_reply(client, job_files, tmp_path):
    name = 'a"; b\r\nX-Bad: 1 é.txt'
    stored = json.dumps([{**job_files[0]["artifacts"][0], "name": name}])
    db = sqlite3.connect(tmp_path / "projects" / "projects.sqlite", isolation_level=None)
    db.execute("UPDATE jobs SET artifacts=? WHERE id=?", (stored, job_files[0]["job_id"]))
    db.close()
    reply = client.get(file_url(job_files[0], quote(name)))
    assert (reply.status_code, reply.content) == (200, b"first")
    assert "x-bad" not in reply.headers
    sent = reply.headers["content-disposition"]
    assert sent == "attachment; filename*=UTF-8''" + quote(name, safe="")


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


def test_cli_deletes_all_kept_files_only_when_confirmed(tmp_path):
    env = {**os.environ, "VES_DATA_DIR": str(tmp_path / "projects")}

    def run(*args):
        command = [sys.executable, "-m", "ves.cli", *args]
        return subprocess.run(command, env=env, capture_output=True, text=True, check=False)

    pid = json.loads(run("create-project", "--name", "Kept", "--key", "kept").stdout)["project_id"]
    ids = []
    for key in ("one", "two", "three"):
        path = tmp_path / f"{key}.json"
        path.write_text(json.dumps(job_request(pid, 0, key, fail=True)), "utf-8")
        ids.append(json.loads(run("submit-job", str(path)).stdout)["job_id"])
    run("run-jobs")
    listed = json.loads(run("kept-files").stdout)
    assert {job["job_id"] for job in listed["jobs"]} == set(ids)

    asked = run("delete-kept-files", "--all")
    assert asked.returncode == 1
    error = json.loads(asked.stderr.splitlines()[-1])["error"]
    assert error["code"] == "not_confirmed"
    assert f"3 jobs keep {listed['total_bytes']} bytes" in error["message"]
    assert json.loads(run("kept-files").stdout) == listed
    assert run("delete-kept-files").returncode == 2

    one = json.loads(run("delete-kept-files", "--job-id", ids[0]).stdout)
    assert one["left_bytes"] == 0
    assert json.loads(run("kept-files").stdout)["total_jobs"] == 2
    done = json.loads(run("delete-kept-files", "--all", "--yes").stdout)
    assert done == {"deleted_jobs": 2, "delete_pending": [], "failed": []}
    assert json.loads(run("kept-files").stdout)["jobs"] == []


def test_real_local_mcp_stdio_uses_same_store(tmp_path):
    async def check():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "ves.cli", "--data-dir", str(tmp_path), "mcp"],
            env=dict(os.environ),
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                hello = await session.initialize()
                tools = await session.list_tools()
                named = {t.name for t in tools.tools}
                for step in ("list_build_rules", "check_vehicle", "submit_job", "get_rule_report"):
                    assert step in hello.instructions and step in named
                # A picture has no schema.
                assert {t.name for t in tools.tools if t.outputSchema is None} == {
                    "get_drawing",
                    "get_build_picture",
                }
                assert {t.name for t in tools.tools} == {
                    "list_capabilities",
                    "create_project",
                    "get_project",
                    "list_projects",
                    "list_revisions",
                    "submit_command",
                    "inspect_assembly",
                    "get_graph_status",
                    "check_vehicle",
                    "submit_job",
                    "get_job",
                    "list_jobs",
                    "cancel_job",
                    "compare_builds",
                    "compare_revisions",
                    "list_concerns",
                    "add_concern",
                    "list_kept_files",
                    "delete_old_kept_files",
                    "get_storage",
                    "get_settings",
                    "set_keep_drawings",
                    "list_drawings",
                    "get_drawing",
                    "get_build_picture",
                    "delete_unused_drawings",
                    "list_build_rules",
                    "propose_build_rule",
                    "list_deviations",
                    "get_rule_report",
                    "get_rule_findings",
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
                assert [j["report"] for j in listed.structuredContent["result"]] == [None]
                assert job["report"]
                return pid

    pid = asyncio.run(asyncio.wait_for(check(), timeout=30))
    assert ProjectService(tmp_path).get_project(pid).revision == 2


def called(server, tool, **arguments):
    async def run():
        try:
            return (await server.call_tool(tool, arguments))[1]
        except ToolError as error:
            return str(error)

    return asyncio.run(run())


def test_an_ai_client_reads_only_what_is_wrong_with_its_own_command(tmp_path):
    server = create_server(tmp_path)
    pid = called(server, "create_project", name="Car", creation_key="car")["project_id"]
    spec = {"vehicle_id": str(uuid4()), "name": "Car", "length_mm": 4780, "provenance": "Drawn"}
    spec["unknown_reasons"] = {}
    command = {
        "schema_version": "1.4",
        "project_id": pid,
        "base_revision": 0,
        "idempotency_key": "spec",
        "operation": "set_vehicle_spec",
        "args": spec,
    }
    refused = called(server, "submit_command", command=command)
    assert "needs an explicit unknown reason" in refused and len(refused) < 1000
    assert "width_mm" in refused and "rim_diameter_in" in refused  # All of them at once.
    assert "MaterialArgs" not in refused and "define_part" not in refused
    outline = {"outline_id": str(uuid4()), "slug": "side", "view": "side", "closed": True}
    outline |= {"points": [[0, 0], [1, 0], [1, 1]], "corners": [], "provenance": "Traced"}
    command |= {"operation": "define_outline", "args": outline}
    late = called(server, "submit_command", command=command | {"base_revision": -1})
    assert late.startswith("submit_command: command.base_revision: ") and ";" not in late
    old = called(server, "submit_command", command=command | {"schema_version": "1.0"})
    assert "define_outline needs schema_version 1.3" in old and len(old) < 300
    assert "operation" in called(server, "submit_command", command=command | {"operation": "x"})
    both = called(server, "submit_command", command=command | {"args": spec, "base_revision": -1})
    assert "command.base_revision" in both and "args: outline_id" in both and len(both) < 1500
    text = called(server, "submit_command", command=json.dumps(command | {"args": {}}))
    assert "args: outline_id: Field required" in text and "MaterialArgs" not in text
    for wrong in ([], None, {}):
        found = called(server, "submit_command", command=command | {"operation": wrong})
        assert "command.operation" in found and "MaterialArgs" not in found and len(found) < 1500
    done = called(server, "submit_command", command=command)
    assert done["new_revision"] == 1 and "snapshot" not in done


def test_an_ai_client_first_gets_what_failed():
    checks = [{"result": r, "sentence": r} for r in ("pass", "fail", "not_measured", "pass")]
    job = Job.model_construct(
        job_type="vehicle-build", report={"checks": checks, "assumptions": ["a"], "result": "fail"}
    )
    found = brief(job).report
    assert [c["result"] for c in found["checks"]] == ["fail", "not_measured"]
    assert found["not_shown"] == {"passed_checks": 2, "assumptions": 1}
    assert found["result"] == "fail" and "assumptions" not in found
    assert len(job.report["checks"]) == 4  # The stored report stays whole.
    for other in ({"checks": "damaged"}, None):
        assert brief(Job.model_construct(job_type="vehicle-build", report=other)).job_type
    smoke = Job.model_construct(job_type="cad-smoke", report={"checks": checks})
    assert brief(smoke) is smoke


def test_the_size_of_a_drawing_is_told():
    def picture(**how):
        file = io.BytesIO()
        Image.new("RGB", (40, 30)).save(file, "JPEG", **how)
        return file.getvalue()

    turned = Image.Exif()
    turned[274] = 6
    assert pixels(picture()) == ["40 pixels wide, 30 high"]
    assert pixels(picture(exif=turned)) == ["30 pixels wide, 40 high"]
    assert pixels(b"no picture") == pixels(picture()[:20]) == []


def test_an_ai_client_gets_long_parameters_only_when_it_asks(tmp_path):
    server = create_server(tmp_path)

    def params(**asked):
        found = called(server, "list_capabilities", **asked)
        return {kind["name"]: kind["params"] for kind in found["job_types"]}

    short, full = params(), params(job_type="cad-recipe")
    assert "job_type=cad-recipe" in short["cad-recipe"] and full["cad-recipe"]["properties"]
    assert short["build-rules-check"] == full["build-rules-check"]
    assert "There is no job type" in called(server, "list_capabilities", job_type="x")


def test_a_stored_project_that_cannot_be_read_is_not_blamed_on_the_request(tmp_path):
    server = create_server(tmp_path)
    pid = called(server, "create_project", name="Car", creation_key="car")["project_id"]
    data = b'{"nome": "Car"}'
    with ProjectService(tmp_path)._connect() as db:
        digest = hashlib.sha256(data).hexdigest()
        db.execute("UPDATE revision_data SET data=?,sha256=?", (zlib.compress(data), digest))
    for tool in ("get_project", "check_vehicle"):
        said = called(server, tool, project_id=pid)
        assert "What is stored cannot be read" in said and "nome" not in said


@pytest.mark.parametrize(
    ("tool", "field", "wrong"),
    [
        ("create_project", "name", {"name": ""}),
        ("create_project", "name", {"name": "x" * 500}),
        ("create_project", "creation_key", {"creation_key": ""}),
        ("create_project", "creation_key", {"creation_key": "x" * 200}),
        ("set_keep_drawings", "expected_version", {"expected_version": -5}),
    ],
)
def test_a_wrong_request_is_not_called_damaged_data(tmp_path, tool, field, wrong):
    right = {"name": "Car", "creation_key": "car"}
    if tool == "set_keep_drawings":
        right = {"keep_drawings": "on_request", "expected_version": 0}
    said = called(create_server(tmp_path), tool, **right | wrong)
    assert f"{field}: " in said and "stored" not in said and "damaged" not in said


def test_an_empty_list_can_be_read_as_text(tmp_path):
    server = create_server(tmp_path)
    pid = called(server, "create_project", name="Car", creation_key="car")["project_id"]

    async def run():
        return [await server.call_tool(tool, {"project_id": pid}) for tool in tools]

    tools = "list_jobs", "inspect_assembly"
    for content, whole in asyncio.run(run()):
        assert [c.text for c in content] == ["[]"] and whole == {"result": []}


def test_the_check_of_a_vehicle_says_each_thing_once():
    once, twice = ({"code": "missing", "sentence": f"No {name}"} for name in ("door", "body"))
    check = VehicleCheck(
        revision=1, buildable=False, complete=False, missing=[twice], left_out=[once, twice]
    )
    said = lacking(check).model_dump(mode="json")
    assert [i["sentence"] for i in said["missing"]] == ["No body", "No door"]
    assert "left_out" not in said
