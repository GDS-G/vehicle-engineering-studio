"""Pictures of a built vehicle, drawn from invented boxes in a GLB file made by hand."""

import asyncio
import base64
import io
import json
import sqlite3
from types import SimpleNamespace
from uuid import uuid4

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from test_drawings import PNG, digest, folder, keep, project, service  # noqa: F401

import ves.drawings
from ves import pictures
from ves.jobs import JobService
from ves.mcp import create_server
from ves.service import DomainError

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
SIDES = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]


def glb(*boxes, spoil=None):
    """Boxes as (name, low, high) in metres, in the project frame below a turned root node."""
    blob, scene = b"", {"accessors": [], "bufferViews": [], "meshes": [], "nodes": [{"name": "v"}]}

    def add(data, kind, count):
        nonlocal blob
        scene["bufferViews"].append({"byteOffset": len(blob), "byteLength": len(data)})
        view = len(scene["bufferViews"]) - 1
        scene["accessors"].append({"bufferView": view, "componentType": kind, "count": count})
        blob += data + bytes(-len(data) % 4)
        return view

    for name, low, high in boxes:
        ends = np.array([low, high])
        places = [[ends[i >> 2 & 1][0], ends[i >> 1 & 1][1], ends[i & 1][2]] for i in range(8)]
        pieces = []
        for a, b, c, d in SIDES:
            corners = np.array([places[n] for n in (a, b, c, d)], "<f4")
            at = add(corners.tobytes(), 5126, 4)
            order = add(np.array([0, 1, 2, 0, 2, 3], "<u2").tobytes(), 5123, 6)
            pieces.append({"attributes": {"POSITION": at}, "indices": order})
        scene["meshes"].append({"primitives": pieces})
        scene["nodes"].append({"name": name, "mesh": len(scene["meshes"]) - 1})
    if spoil:
        spoil(scene)
    text = json.dumps(scene).encode()
    text += b" " * (-len(text) % 4)
    size = [len(n).to_bytes(4, "little") for n in (text, blob)]
    head = b"glTF" + (2).to_bytes(4, "little") + bytes(4)
    return head + size[0] + b"JSON" + text + size[1] + b"BIN\0" + blob


# A long body with a mark at its front, on its left side and on its top.
CAR = glb(
    ("body", (-2, -0.8, 0.2), (2, 0.8, 1.2)),
    ("nose", (2, -0.2, 0.4), (2.2, 0.2, 0.6)),
    ("door", (0, 0.8, 0.4), (0.8, 0.85, 1.0)),
    ("roof", (-1, -0.5, 1.2), (0, 0.5, 1.5)),
)


def seen(data):
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).astype(int)


def middle(picture, colour):
    """Middle of all pixels with the tone of this colour, in shares of the picture."""
    tone = np.array(colour) / max(colour)
    brightest = picture.max(2, keepdims=True)
    near = np.abs(picture / np.maximum(brightest, 1) - tone).max(2) < 0.02
    near[-40:] = False  # The names below the picture.
    rows, columns = np.nonzero(near)
    return (
        (columns.mean() / picture.shape[1], rows.mean() / picture.shape[0]) if len(rows) else None
    )


def test_each_view_shows_the_car_from_its_side():
    parts = pictures.read(CAR)
    assert [p.name for p in parts] == ["body", "nose", "door", "roof"]
    assert max(f.max() for f in parts[0].faces) == pytest.approx(2000)
    found = pictures.colours_of(["nose", "door", "roof"])
    nose, door, roof = (found[name] for name in ("nose", "door", "roof"))
    shown = {view: seen(pictures.draw(parts, view)) for view in pictures.VIEWS}
    assert all(p.shape == (pictures.HEIGHT, pictures.WIDTH, 3) for p in shown.values())
    left, front, rear, top = (shown[v] for v in ("left", "front", "rear", "top"))
    assert middle(left, nose)[0] < 0.1 and 0.3 < middle(left, door)[0] < 0.5
    assert middle(left, roof)[1] < middle(left, door)[1]
    # Seen from the front, the left side of the car is on the right.
    assert middle(front, door)[0] > 0.6 and middle(front, nose)
    assert middle(rear, door)[0] < 0.4 and middle(rear, nose) is None
    assert middle(top, nose)[0] < 0.1 and middle(top, door)[1] > 0.6


def test_a_missing_part_is_written_on_the_picture():
    parts = pictures.read(CAR)
    plain, marked = (seen(pictures.draw(parts, "left", m))[36:60] for m in ((), ("bumper",)))
    red = (marked[..., 0] - marked[..., 1] > 100).sum()
    assert red > 50 and not (plain[..., 0] - plain[..., 1] > 100).any()


def test_a_part_keeps_its_colour_and_words_go_below_the_title():
    parts = pictures.read(CAR)
    tones = [seen(pictures.draw(p, "left")) for p in (parts, parts[:1] + parts[2:])]
    assert all(middle(t, pictures.colours_of(["door"])["door"]) for t in tones)
    plain, said = (seen(pictures.draw(parts, "left", (), a)) for a in ("", "S5: " + "word " * 200))
    changed = np.nonzero((plain != said).any(2))[0]
    assert len(changed) and 80 < changed.min() and changed.max() < 130


def mark_in(picture):
    """The box around all pixels in the colour of a mark, below the words."""
    rows, columns = np.nonzero((abs(picture - np.array(pictures.MARK)) < 12).all(2))
    keep = rows > pictures.TOP - 5
    rows, columns = rows[keep], columns[keep]
    return (columns.min(), rows.min(), columns.max(), rows.max()) if len(rows) else None


def line(view, points, closed=False, use="panel"):
    """What a picture needs of an Outline."""
    corners = list(range(len(points)))
    return SimpleNamespace(
        slug="gate", view=view, points=points, closed=closed, corners=corners, use=use
    )


def test_the_words_never_cover_the_car():
    parts = pictures.read(CAR)
    words = {"missing": ["x" * 200], "about": "word " * 200, "unbuilt": ["y" * 200]}
    mark = pictures.mark_of(None, None, "left")
    for view in pictures.VIEWS:
        plain, full = (
            seen(pictures.draw(parts, view, **more)) for more in ({}, words | {"mark": mark})
        )
        assert (plain[40 : pictures.TOP - 2] > 245).all()
        assert (plain[pictures.TOP :] == full[pictures.TOP :]).all()


def test_the_place_of_a_concern_is_marked():
    parts = pictures.read(CAR)

    def drawn(view, box=None, outline=None):
        mark = pictures.mark_of(box, outline, view)
        return mark.words, mark_in(seen(pictures.draw(parts, view, mark=mark)))

    # At the front of the car, which is on the left as seen from its left side.
    words, (left, _, right, _) = drawn("left", box=(1900, 700, 400, 2000, 800, 500))
    assert "marked" in words and right < pictures.WIDTH * 0.2 and right - left >= 20
    _, spot = drawn("left", box=(0, 800, 500, 0, 800, 500))  # One place is still seen.
    assert spot[2] - spot[0] >= pictures.LEAST_MARK - 4
    # An open line of the rear view is the left half, and its other half is drawn too.
    half = line("rear", [(0.0, 1100.0), (700.0, 1100.0), (700.0, 300.0), (0.0, 300.0)])
    words, (left, top, right, low) = drawn("rear", outline=half)
    assert "gate is marked" in words and low - top > 100
    assert abs(left + right - pictures.WIDTH) < 30  # The door makes the car wider on one side.
    # So does a closed line of the rear view, but an opening is drawn whole.
    door = [(200.0, 900.0), (600.0, 900.0), (600.0, 400.0), (200.0, 400.0)]
    for use, twins in (("panel", 2), ("opening", 1)):
        mark = pictures.mark_of(None, line("rear", door, True, use), "rear")
        assert len(mark.lines) == twins and mark.lines[0][0] == mark.lines[0][-1]
    # Without corners the mark is the smooth line that the build has, not straight strokes.
    smooth = line("side", [(0.0, 300.0), (500.0, 600.0), (900.0, 300.0)])
    smooth.corners = []
    assert len(pictures.mark_of(None, smooth, "left").lines[0]) > 10
    words, spot = drawn("left", outline=half)
    assert "in the view rear" in words and spot is None
    words, spot = drawn("top", outline=line("plan", [(1000.0, 0.0), (1000.0, 500.0)]))
    assert spot[0] < pictures.WIDTH / 2 and spot[3] - spot[1] > 100
    words, spot = drawn(
        "left", outline=line("side", [(0.0, 300.0), (500.0, 300.0), (0, 900)], True)
    )
    assert "marked" in words and spot
    words, spot = drawn("left")
    assert "nothing is marked" in words and spot is None


def test_no_two_parts_look_alike():
    names = ["frame", "body", "front-door-line-left", "front-door-line-right"]
    names += ["hood-line", "trunk-line", "tailgate-plan", "front-door-left", "rear-door-left"]
    colours = pictures.colours_of(names)
    assert colours == pictures.colours_of(names[::-1])
    found = [np.array(c) for c in colours.values()]
    pairs = [abs(a - b).max() for i, a in enumerate(found) for b in found[:i]]
    assert min(pairs) >= 25
    many = pictures.colours_of([f"part-{i}" for i in range(60)])
    assert len(many) == 60 and len(set(many.values())) > 50


def damaged():
    def lost(scene):
        scene["bufferViews"].pop()

    def endless(scene):
        scene["accessors"][0]["count"] = 10**9

    yield b""
    yield b"glTF"
    yield CAR[: len(CAR) // 2]
    yield glb(("a", (0, 0, 0), (1, 1, 1)), spoil=lost)
    yield glb(("a", (0, 0, 0), (1, 1, 1)), spoil=endless)
    yield glb(("a", (0, 0, 0), (float("nan"), 1, 1)))
    yield glb(("a", (0, 0, 0), (float("inf"), 1, 1)))


@pytest.mark.parametrize("data", damaged())
def test_a_damaged_model_is_refused(data):
    with pytest.raises(pictures.Unreadable):
        pictures.draw(pictures.read(data), "left")


def test_a_build_without_parts_has_no_picture():
    with pytest.raises(pictures.Unreadable, match="no parts"):
        pictures.draw(pictures.read(glb()), "left")


def built(service, pid, job_type="vehicle-build", status="succeeded", model=CAR):  # noqa: F811
    kept, job_id = service.projects.artifacts.put(model), str(uuid4())
    files = [{"name": "vehicle.glb", "artifact_id": kept.artifact_id, "size_bytes": len(model)}]
    report = {"parts": [{"name": "body", "built": True}, {"name": "bumper", "built": False}, 3]}
    with service.projects._connect() as db:
        db.execute(
            "INSERT INTO jobs (id,project_id,key,request,job_type,params,inputs,base_revision,"
            "status,max_attempts,timeout_s,next_run,created_at,artifacts,report) VALUES "
            "(?,?,?,'{}',?,'{}','{}',0,?,1,60,0,'2026-01-01T00:00:00Z',?,?)",
            (job_id, str(pid), job_id, job_type, status, json.dumps(files), json.dumps(report)),
        )
    return job_id


def test_an_ai_client_sees_a_build_only_when_the_person_shares(service, monkeypatch):  # noqa: F811
    pid, server = project(service), create_server(service.projects.root)

    def ask(job_id, view="left", **more):
        call = server.call_tool("get_build_picture", {"job_id": job_id, "view": view} | more)
        return asyncio.run(call)[0]

    job = built(service, pid)
    with pytest.raises(ToolError, match="has not shared"):
        ask(job)
    assert service.projects.activity().entries == []
    service.share(pid, True)
    picture = ask(job)
    assert picture.type == "image" and picture.mimeType == "image/png"
    (entry,) = service.projects.activity().entries
    assert (entry.action, entry.by, entry.subject) == ("build_picture_read", "ai", job)
    assert (entry.project_id, entry.name) == (pid, None) and entry.size_bytes > 1000
    assert service.projects.activity(deletions=True).entries == []
    for wrong, code in (
        (built(service, pid, job_type="mock"), "builds no car"),
        (built(service, pid, status="failed"), "It is failed"),
        (built(service, pid, model=b"no model"), "cannot be drawn"),
    ):
        with pytest.raises(ToolError, match=code):
            ask(wrong)
    with pytest.raises(ToolError):
        ask(job, "inside")
    with pytest.raises(ToolError, match="no such rule or concern"):
        ask(job, about="S999")
    assert ask(job, about="S5").data != picture.data

    def full(*_):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(ves.drawings, "record_activity", full)
    with pytest.raises((sqlite3.Error, DomainError)):
        service.show_build(JobService(service.projects), job, "left")
    assert len(service.projects.activity().entries) == 2


def test_no_picture_if_the_sharing_ends_while_it_is_made(service, monkeypatch):  # noqa: F811
    pid = project(service)
    job, jobs = built(service, pid), JobService(service.projects)
    keep(service, pid)
    drawing = digest(PNG)

    def ends(result):
        def call(*_):
            service.share(pid, False)
            return result

        return call

    service.share(pid, True)
    monkeypatch.setattr(pictures, "draw", ends(b"picture"))
    with pytest.raises(DomainError) as error:
        service.show_build(jobs, job, "left")
    assert error.value.code == "drawings_not_shared"
    service.share(pid, True)
    opened = service.open(pid, drawing)
    monkeypatch.setattr(service, "open", ends(opened))
    with pytest.raises(DomainError) as error:
        service.show(pid, drawing)
    assert error.value.code == "drawings_not_shared"
    assert service.projects.activity().entries == []


def test_looking_at_builds_pushes_no_deletion_out(service, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ves.service, "ACTIVITIES", 2)
    monkeypatch.setattr(pictures, "draw", lambda *_: b"picture")
    pid = project(service)
    service.share(pid, True)
    job, jobs = built(service, pid), JobService(service.projects)
    with service.projects._connect() as db:
        ves.service.record_activity(db, "drawing_deleted", "person", str(pid), "x", 1)
    for _ in range(4):
        service.show_build(jobs, job, "top")
    actions = [e.action for e in service.projects.activity().entries]
    assert actions == ["build_picture_read"] * 2 + ["drawing_deleted"]


def test_an_ai_client_sees_the_place_of_a_concern(service):  # noqa: F811
    pid, server = project(service), create_server(service.projects.root)
    service.share(pid, True)
    job = built(service, pid)

    def ask(tool, **fields):
        return asyncio.run(server.call_tool(tool, {"job_id": job} | fields))

    told = {"kind": "design", "title": "Look here", "part": "body", "idempotency_key": "one"}
    told["box_mm"] = (1900, 700, 400, 2000, 800, 500)
    made = ask("add_concern", concern=told)[1]["concern"]["id"]
    for about, there in ((made, True), ("S5", False)):
        (picture,) = ask("get_build_picture", view="left", about=about)
        assert bool(mark_in(seen(base64.b64decode(picture.data)))) == there
