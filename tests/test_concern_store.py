"""Quality concerns that AI clients add to a build. All builds here are invented rows."""

import asyncio
import json
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError

import ves.concern_store
from ves.api import create_app
from ves.backup import create_backup
from ves.concern_store import ConcernStore
from ves.contracts import AddConcern, CloseConcern, CreateProject
from ves.jobs import JobService
from ves.mcp import create_server
from ves.service import DomainError, ProjectService

TOKEN = "local-test-token-0123456789abcdef0123456789"
OWN = {"id": "door-gap", "kind": "design", "code": "gap", "title": "The gap is wide"}


@pytest.fixture
def store(tmp_path):
    return ConcernStore(JobService(ProjectService(tmp_path / "projects")))


def build(store, job_type="vehicle-build", status="succeeded"):
    projects, job_id = store.jobs.projects, str(uuid4())
    pid = projects.create_project(CreateProject(name="Car", creation_key="car")).project_id
    with projects._connect() as db:
        db.execute(
            "INSERT INTO jobs (id,project_id,key,request,job_type,params,inputs,base_revision,"
            "status,max_attempts,timeout_s,next_run,created_at,artifacts,report) VALUES "
            "(?,?,?,'{}',?,'{}','{}',0,?,1,60,0,'2026-01-01T00:00:00Z','[]',?)",
            (job_id, str(pid), job_id, job_type, status, json.dumps({"concerns": [OWN]})),
        )
    return UUID(job_id)


def concern(key="one", **fields):
    fields = {"kind": "design", "title": "The door is open", "idempotency_key": key} | fields
    return AddConcern(**fields)


def refused(code, call, *arguments):
    with pytest.raises(DomainError) as error:
        call(*arguments)
    assert error.value.code == code


def test_an_added_concern_stays_apart_from_the_report(store):
    job, other = build(store), build(store)
    box = (0, 0, 0, 10, 10, 10)
    made = store.add(job, concern(part="body", box_mm=box, severity="high"))
    assert (made.by, made.state, made.version, made.concern.box_mm) == ("ai", "open", 1, box)
    assert UUID(made.concern.id) and made.concern.code == "from_ai_client"
    found = store.all(job)
    assert [c.id for c in found.concerns] == ["door-gap"] and found.added == [made]
    assert store.jobs.get(job).report == {"concerns": [OWN]}
    assert store.all(other).added == []


def test_the_same_request_adds_one_concern(store):
    job, other = build(store), build(store)
    made = store.add(job, concern())
    assert store.add(job, concern()) == made and len(store.all(job).added) == 1
    refused("idempotency_conflict", store.add, job, concern(title="Another one"))
    refused("idempotency_conflict", store.add, other, concern())


def test_only_a_finished_build_takes_a_concern(store):
    for fields in ({"job_type": "mock"}, {"status": "running"}, {"status": "failed"}):
        refused("no_finished_build", store.add, build(store, **fields), concern())
    refused("not_found", store.add, uuid4(), concern())
    refused("invalid_concern", store.add, build(store), concern(box_mm=(9, 0, 0, 1, 1, 1)))


def test_open_concerns_are_limited_until_the_person_closes_one(store, monkeypatch):
    monkeypatch.setattr(ves.concern_store, "MOST_OPEN", 2)
    job = build(store)
    first = store.add(job, concern("1"))
    store.add(job, concern("2"))
    refused("concerns_full", store.add, job, concern("3"))
    store.add(build(store), concern("4"))
    close = CloseConcern(expected_version=1, idempotency_key="c")
    store.close(job, UUID(first.concern.id), close)
    store.add(job, concern("3"))


def test_closing_needs_the_version_that_was_read_and_keeps_the_entry(store):
    job, other = build(store), build(store)
    made = store.add(job, concern())
    name = UUID(made.concern.id)

    def close(version=1, key="close", reason="It is meant so"):
        return CloseConcern(expected_version=version, idempotency_key=key, reason=reason)

    refused("stale_version", store.close, job, name, close(version=2))
    refused("not_found", store.close, other, name, close())
    done = store.close(job, name, close())
    assert (done.state, done.version, done.reason) == ("closed", 2, "It is meant so")
    assert done.concern == made.concern and done.closed_at
    assert store.close(job, name, close()) == done and store.all(job).added == [done]
    refused("stale_version", store.close, job, name, close(key="again"))
    refused("already_closed", store.close, job, name, close(version=2, key="again"))
    with store.jobs.projects._connect() as db:
        assert db.execute("SELECT count(*) FROM added_concerns").fetchone() == (2,)


def test_a_damaged_entry_is_counted_and_named_by_the_backup(store, tmp_path):
    job = build(store)
    bad, good = store.add(job, concern("1")), store.add(job, concern("2"))
    with store.jobs.projects._connect() as db:
        db.execute("UPDATE added_concerns SET data='{' WHERE id=?", (bad.concern.id,))
    found = store.all(job)
    assert (found.added, found.added_unreadable) == ([good], 1)
    refused("concern_unreadable", store.add, job, concern("1"))
    close = CloseConcern(expected_version=1, idempotency_key="c")
    refused("concern_unreadable", store.close, job, UUID(bad.concern.id), close)
    with pytest.raises(DomainError, match=f"added concern {bad.concern.id} cannot be read"):
        create_backup(store.jobs.projects.root, tmp_path / "backup")


def test_an_ai_client_adds_and_only_the_window_closes(store):
    job, root = build(store), store.jobs.projects.root
    server = create_server(root)

    def call(tool, **arguments):
        return asyncio.run(server.call_tool(tool, arguments))[1]

    asked = concern(severity="high").model_dump(mode="json")
    made = call("add_concern", job_id=str(job), concern=asked)
    assert call("list_concerns", job_id=str(job))["added"] == [made]
    with pytest.raises(ToolError, match="Extra inputs"):
        call("add_concern", job_id=str(job), concern=asked | {"by": "person"})
    tools = {t.name for t in asyncio.run(server.list_tools())}
    assert not {name for name in tools if "close" in name}
    with TestClient(create_app(root, TOKEN, run_jobs=False)) as client:
        client.headers["Authorization"] = f"Bearer {TOKEN}"
        url = f"/v1/jobs/{job}/added-concerns/{made['concern']['id']}/close"
        close = {"expected_version": 1, "idempotency_key": "close"}
        assert client.post(url, json=close).json()["state"] == "closed"
        assert client.post(url, json=close | {"idempotency_key": "x"}).status_code == 409
        (entry,) = client.get(f"/v1/jobs/{job}/concerns").json()["added"]
    assert (entry["state"], entry["version"]) == ("closed", 2)


@pytest.mark.parametrize("field", ["title", "part", "unclear", "assumed", "settle"])
def test_a_concern_needs_words(field):
    with pytest.raises(ValidationError):
        concern(**{field: " \n"})


def test_a_concern_names_a_part_of_the_build_or_none(store):
    job = build(store)
    store.add(job, concern("before", part="front-door"))  # An older report names no parts.
    parts = [{"name": "body", "built": True}, {"name": "front-door-left", "built": False}]
    with store.jobs.projects._connect() as db:
        db.execute("UPDATE jobs SET report=?", (json.dumps({"parts": parts}),))
    with pytest.raises(DomainError, match="body, front-door-left") as error:
        store.add(job, concern(part="front-door"))
    assert error.value.code == "unknown_part"
    store.add(job, concern("1", part="front-door-left"))
    store.add(job, concern("2"))
    # The same request as before still gives its entry.
    assert store.add(job, concern("before", part="front-door")).concern.part == "front-door"
