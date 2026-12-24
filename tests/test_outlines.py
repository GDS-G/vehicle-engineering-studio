"""Outlines in a project. The shapes are invented and describe no vehicle."""

import asyncio
import json
import os
import sys
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from ves.api import create_app
from ves.backup import create_backup, restore_backup
from ves.contracts import MAX_OUTLINE_POINTS, MAX_OUTLINES, Command, CreateProject, Snapshot
from ves.outline import Outline
from ves.service import DomainError, ProjectService, read_revision

DRAWING = {
    "sha256": "sha256:" + "a" * 64,
    "view": "left",
    "mm_per_pixel": 2.5,
    "position_mm": [100.0, 700.0],
    "quarter_turns": 1,
}


def outline(slug="side", outline_id=None, **changes):
    return {
        "outline_id": outline_id or str(uuid4()),
        "slug": slug,
        "view": "side",
        "use": "silhouette",
        "closed": True,
        "x": None,
        "points": [[2000.0, 300.0], [900.0, 1200.0], [-1900.0, 350.0]],
        "corners": [0],
        "accuracy_mm": None,
        "provenance": "Invented test shape",
        "drawing": DRAWING,
        **changes,
    }


def line(slug, count):
    points = [[4.0 * i, 700.0] for i in range(count)]
    return outline(slug, use="panel", closed=False, corners=[], points=points)


def command(project_id, base, operation, args, version="1.3"):
    return {
        "schema_version": version,
        "project_id": str(project_id),
        "base_revision": base,
        "idempotency_key": str(uuid4()),
        "operation": operation,
        "args": args,
    }


class Studio:
    def __init__(self, root):
        self.service = ProjectService(root)
        request = CreateProject(name="Outlines", creation_key="o")
        self.id = self.service.create_project(request).project_id

    def do(self, operation, args, version="1.3", base=None):
        base = self.service.get_project(self.id).revision if base is None else base
        request = command(self.id, base, operation, args, version)
        return self.service.submit(Command.model_validate(request)).snapshot

    def saved(self, revision=None):
        return self.service.get_project(self.id, revision).model_dump(mode="json")


@pytest.fixture
def studio(tmp_path):
    return Studio(tmp_path / "projects")


def refused(code, call, *args, **options):
    with pytest.raises(DomainError) as error:
        call(*args, **options)
    assert error.value.code == code
    return str(error.value)


def test_an_outline_is_saved_replaced_and_removed(studio):
    first, second = outline(), outline("rear-door", use="opening")
    studio.do("define_outline", first)
    studio.do("define_outline", second)
    assert studio.saved()["outlines"] == [first, second]
    changed = {**first, "points": [[2100.0, 300.0], *first["points"][1:]], "accuracy_mm": 4.0}
    studio.do("define_outline", changed)
    assert studio.saved()["outlines"] == [changed, second]
    assert studio.saved(2)["outlines"] == [first, second]
    studio.do("remove_outline", {"outline_id": first["outline_id"]})
    assert studio.saved()["outlines"] == [second]
    unknown = {"outline_id": first["outline_id"]}
    refused("not_found", studio.do, "remove_outline", unknown)
    assert studio.saved()["revision"] == 4


def test_a_project_without_outlines_stays_as_it_was(studio):
    studio.do("create_checkpoint", {"label": "Before"}, "1.0")
    refused("not_found", studio.do, "remove_outline", {"outline_id": str(uuid4())})
    before = studio.saved()
    assert before["schema_version"] == "1.0" and "outlines" not in before
    item = outline()
    assert studio.do("define_outline", item).schema_version == "1.3"
    studio.do("remove_outline", {"outline_id": item["outline_id"]})
    studio.do("create_checkpoint", {"label": "After"}, "1.0")
    after = studio.saved()
    assert after["schema_version"] == "1.3" and after["outlines"] == []


def test_rollback_restores_the_outlines(studio):
    item = outline()
    studio.do("define_outline", item)
    studio.do("define_outline", {**item, "slug": "changed"})
    studio.do("rollback", {"revision": 1})
    assert studio.saved()["outlines"] == [item]
    studio.do("rollback", {"revision": 0})
    assert studio.saved()["schema_version"] == "1.0" and "outlines" not in studio.saved()
    studio.do("rollback", {"revision": 2})
    assert studio.saved()["outlines"][0]["slug"] == "changed"


def test_other_edits_keep_the_outlines(studio):
    item = outline()
    studio.do("define_outline", item)
    material = {
        "material_id": str(uuid4()),
        "slug": "steel",
        "base_color_rgba": [0.5, 0.5, 0.5, 1.0],
    }
    studio.do("define_material", material, "1.1")
    node = {"node_id": "n", "kind": "k", "generator": "mock", "generator_version": "1"}
    studio.do("define_node", node, "1.2")
    saved = studio.saved()
    assert saved["schema_version"] == "1.3" and saved["outlines"] == [item]
    assert saved["assembly"]["materials"] and saved["graph"]["nodes"]


def test_a_stale_or_older_command_is_refused(studio):
    studio.do("define_outline", outline())
    refused("stale_revision", studio.do, "define_outline", outline("b"), base=0)
    with pytest.raises(ValidationError, match="define_outline needs schema_version 1.3"):
        studio.do("define_outline", outline("b"), "1.2")
    with pytest.raises(ValidationError, match="remove_outline needs schema_version 1.3"):
        studio.do("remove_outline", {"outline_id": str(uuid4())}, "1.2")
    assert studio.saved()["revision"] == 1


def test_a_slug_names_one_outline(studio):
    studio.do("define_outline", outline())
    message = refused("invalid_outline", studio.do, "define_outline", outline())
    assert "Duplicate outline slug: side" in message


def test_the_number_of_outlines_and_points_is_limited(studio):
    def project(*outlines):
        return {**studio.saved(), "schema_version": "1.3", "outlines": outlines}

    many = [line(f"line-{i}", 2) for i in range(MAX_OUTLINES)]
    Snapshot.model_validate(project(*many))
    with pytest.raises(ValidationError, match=f"at most {MAX_OUTLINES}"):
        Snapshot.model_validate(project(*many, line("one-more", 2)))

    full = [line(f"line-{i}", 500) for i in range(MAX_OUTLINE_POINTS // 500)]
    Snapshot.model_validate(project(*full))
    with pytest.raises(ValidationError, match=f"over {MAX_OUTLINE_POINTS}"):
        Snapshot.model_validate(project(*full, line("one-more", 2)))


END = {
    "view": "front",
    "closed": False,
    "points": [[850.0, 200.0], [900.0, 700.0], [0.0, 1400.0]],
    "corners": [],
    "drawing": None,
}
DOOR = {
    "use": "panel",
    "points": [[900.0, 400.0], [900.0, 1000.0], [-100.0, 1000.0], [-100.0, 400.0]],
}


@pytest.mark.parametrize(
    "change",
    [
        END,
        {**END, "view": "rear"},
        DOOR,
        {**DOOR, "closed": False, "panel": "front_door"},
        {"drawing": {**DRAWING, "size_px": [1200, 800]}},
        {"drawing": {**DRAWING, "tilt_degrees": 2.5, "tilt_error_degrees": 0.5}},
    ],
    ids=["front silhouette", "rear silhouette", "closed panel", "named panel", "size", "tilt"],
)
def test_new_parts_of_an_outline_need_schema_1_6(studio, change):
    item = outline(**change)
    with pytest.raises(ValidationError, match="need schema_version 1.6"):
        studio.do("define_outline", item, "1.5")
    assert studio.do("define_outline", item, "1.6").schema_version == "1.6"
    assert studio.saved()["outlines"] == [item]
    # Without it, older builds can read the project again.
    studio.do("define_outline", outline(outline_id=item["outline_id"]), "1.6")
    assert studio.saved()["schema_version"] == "1.3"
    studio.do("rollback", {"revision": 1}, "1.2")
    assert studio.saved()["schema_version"] == "1.6"


def test_a_project_with_an_older_front_silhouette_opens_unchanged(studio, tmp_path, monkeypatch):
    """Builds before schema 1.6 saved front and rear silhouettes as 1.3."""
    item = outline(**END)
    with monkeypatch.context() as older:
        older.setattr(Outline, "version", lambda *_: "1.3")
        studio.do("define_outline", item)

    def stored(service, revision):
        with service._connect() as db:
            return read_revision(db, str(studio.id), revision)

    before = stored(studio.service, 1)
    assert json.loads(before)["schema_version"] == "1.3"
    assert studio.saved()["schema_version"] == "1.3" and studio.saved()["outlines"] == [item]
    create_backup(studio.service.root, tmp_path / "store.vesbackup")
    restore_backup(tmp_path / "store.vesbackup", tmp_path / "restored")
    assert stored(ProjectService(tmp_path / "restored"), 1) == before

    saved = studio.do("create_checkpoint", {"label": "Next"}, "1.0")
    assert saved.schema_version == "1.6" and stored(studio.service, 1) == before
    studio.do("remove_outline", {"outline_id": item["outline_id"]})
    assert studio.saved()["schema_version"] == "1.3"
    studio.do("rollback", {"revision": 1}, "1.2")
    assert studio.saved()["schema_version"] == "1.6" and studio.saved()["outlines"] == [item]


@pytest.mark.parametrize(
    "version, outlines",
    [
        ("1.2", [END]),
        ("1.4", [END]),
        ("1.3", [DOOR]),
        ("1.3", [END, DOOR]),
        ("1.3", [{**END, "drawing": {**DRAWING, "view": "front", "size_px": [10, 10]}}]),
        ("1.6", [{}]),
    ],
    ids=["too old", "too new", "closed panel", "both", "size", "nothing new"],
)
def test_no_other_project_opens_with_a_wrong_version(studio, version, outlines):
    items = [outline(f"line-{i}", **change) for i, change in enumerate(outlines)]
    with pytest.raises(ValidationError, match="needs schema_version"):
        Snapshot.model_validate({**studio.saved(), "schema_version": version, "outlines": items})


@pytest.mark.parametrize(
    "change",
    [
        {"picture": "data:image/png;base64,AAAA"},
        {"drawing": {**DRAWING, "file_name": "private.png"}},
        {"points": [[0.0, 0.0], [1000.0, 1000.0], [1000.0, 0.0], [0.0, 1000.0]], "corners": [0, 1]},
        {"corners": None},
    ],
    ids=["picture", "file name", "crosses itself", "no corner list"],
)
def test_a_wrong_outline_never_reaches_the_project(studio, change):
    with pytest.raises(ValidationError):
        studio.do("define_outline", outline(**change))
    assert studio.saved()["revision"] == 0


def test_rest_carries_outlines(tmp_path):
    with TestClient(create_app(tmp_path, "t" * 40)) as client:
        client.headers["Authorization"] = "Bearer " + "t" * 40
        project = client.post("/v1/projects", json={"name": "R", "creation_key": "r"}).json()
        url, item = f"/v1/projects/{project['project_id']}", outline()
        request = command(project["project_id"], 0, "define_outline", item)
        for replayed in (False, True):
            reply = client.post(f"{url}/commands", json=request)
            assert reply.status_code == 200, reply.text
            assert reply.json()["replayed"] is replayed
            assert reply.json()["snapshot"]["outlines"] == [item]
        assert client.get(f"{url}/snapshot").json()["outlines"] == [item]
        assert "outlines" not in client.get(f"{url}/snapshot", params={"revision": 0}).json()


def test_mcp_carries_outlines(tmp_path):
    studio, item = Studio(tmp_path), outline()

    async def check():
        arguments = ["-m", "ves.cli", "--data-dir", str(tmp_path), "mcp"]
        params = StdioServerParameters(command=sys.executable, args=arguments, env=dict(os.environ))
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            request = command(studio.id, 0, "define_outline", item)
            result = await session.call_tool("submit_command", {"command": request})
            assert not result.isError, result.content
            assert result.structuredContent["snapshot"]["outlines"] == [item]
            read_back = await session.call_tool("get_project", {"project_id": str(studio.id)})
            assert read_back.structuredContent["outlines"] == [item]

    asyncio.run(check())
    assert studio.saved()["outlines"] == [item]


def test_a_backup_carries_outlines(studio, tmp_path):
    item = outline()
    studio.do("define_outline", item)
    create_backup(studio.service.root, tmp_path / "store.vesbackup")
    restore_backup(tmp_path / "store.vesbackup", tmp_path / "restored")
    restored = ProjectService(tmp_path / "restored").get_project(studio.id)
    assert json.loads(restored.model_dump_json())["outlines"] == [item]
