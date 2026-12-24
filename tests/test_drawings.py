"""Kept drawings, settings and storage. The pictures are invented bytes with a real signature."""

import hashlib
import os
import sqlite3
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

import ves.drawings
from ves.contracts import Command, CreateProject, PlaceDrawing, SetSettings
from ves.drawings import DrawingService
from ves.jobs import JobService
from ves.service import DomainError, ProjectService

PNG = b"\x89PNG\r\n\x1a\n" + b"front" * 100
JPEG = b"\xff\xd8\xff\xe0" + b"side" * 100
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"top" * 100


def digest(data):
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


@pytest.fixture
def folder():
    """Outside the checkout, where the service refuses to keep a drawing."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as path:
        yield Path(path).resolve() / "projects"


@pytest.fixture
def service(folder):
    return DrawingService(ProjectService(folder))


def project(service, name="Drawn"):
    return service.projects.create_project(CreateProject(name=name, creation_key=name)).project_id


def keep(service, pid, data=PNG, name="front view.png"):
    incoming = service.receive(pid, digest(data), name)
    try:
        incoming.write(data)
        return incoming.finish()
    finally:
        incoming.close()


def place(service, pid, view="front", data=PNG, expected=None, **fields):
    change = PlaceDrawing(sha256=digest(data), expected_version=expected, **fields)
    return service.place(pid, view, change)


def age(service, days=2):
    """As if everything had been used some days ago."""
    time = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    with service.projects._connect() as db:
        db.execute("UPDATE drawings SET added_at=?,last_used_at=?", (time, time))


def draw_outline(service, pid, base, data=PNG, slug="front-line"):
    drawing = {
        "sha256": digest(data),
        "view": "front",
        "mm_per_pixel": 2.0,
        "position_mm": [0, 700],
    }
    outline = {
        "outline_id": str(uuid4()),
        "slug": slug,
        "view": "front",
        "closed": False,
        "points": [[0, 0], [100, 50]],
        "corners": [],
        "provenance": "invented",
        "drawing": drawing,
    }
    return submit(service, pid, base, "define_outline", outline), outline["outline_id"]


def submit(service, pid, base, operation, args):
    command = {
        "schema_version": "1.3",
        "project_id": str(pid),
        "base_revision": base,
        "idempotency_key": f"{operation}-{base}",
        "operation": operation,
        "args": args,
    }
    return service.projects.submit(Command.model_validate(command))


def files(service):
    return sorted(p.name for p in service.root.rglob("*") if p.is_file())


def code(call, *args, **kwargs):
    with pytest.raises(DomainError) as error:
        call(*args, **kwargs)
    return error.value.code


def test_a_drawing_is_kept_unchanged_and_read_back(service):
    pid = project(service)
    for data, kind in ((PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")):
        kept = keep(service, pid, data)
        assert (kept.media_type, kept.size_bytes) == (kind, len(data))
        assert (kept.state, kept.file, kept.views, kept.outlines) == ("recent", "ok", [], [])
        shown, file = service.open(pid, digest(data))
        assert b"".join(file) == data and shown == kept
        file.close()
    assert files(service) == sorted(digest(d)[7:] for d in (PNG, JPEG, WEBP))
    # Again, with another name: one file, the first date and the new name.
    again = keep(service, pid, name="other.png")
    first = next(d for d in service.list(pid).drawings if d.sha256 == digest(PNG))
    assert again == first and first.name == "other.png" and len(files(service)) == 3
    assert first.added_at < first.last_used_at
    other = project(service, "Other")
    assert service.list(other).drawings == []
    assert code(service.open, other, digest(PNG)) == "not_found"
    assert code(service.list, uuid4()) == code(keep, service, uuid4()) == "not_found"


def test_a_refused_upload_leaves_nothing(service, monkeypatch):
    pid = project(service)
    monkeypatch.setattr(ves.drawings, "MAX_BYTES", 1000)
    for data, claimed, expected in (
        (PNG, JPEG, "drawing_digest"),
        (b"<svg onload='x'></svg>", None, "drawing_type"),
        (b"", None, "drawing_type"),
        (b"\x89PNG", None, "drawing_type"),
        (PNG * 2, None, "drawing_limit"),
    ):
        incoming = service.receive(pid, digest(claimed or data), "a.png")

        def send(incoming=incoming, data=data):
            incoming.write(data)
            incoming.finish()

        assert code(send) == expected
        incoming.close()
        assert files(service) == [] and service.list(pid).drawings == []
    with service.projects._connect() as db:
        assert db.execute("SELECT count(*) FROM drawings").fetchone() == (0,)


def test_a_bad_name_digest_or_view_is_refused_before_anything_is_saved(service, folder):
    pid = project(service)
    for name in ("", "x" * 256, "\ud800"):
        assert code(service.receive, pid, digest(PNG), name) == "invalid_drawing"
    for bad in ("sha256:../../../evil", digest(PNG)[7:], digest(PNG).upper(), digest(PNG) + "\n"):
        assert code(service.receive, pid, bad, "a.png") == "invalid_drawing"
    assert not service.root.exists() and list(folder.parent.glob("*evil*")) == []
    kept = keep(service, pid, name="x" * 255)
    assert code(place, service, pid, "sideways") == "invalid_drawing"
    assert code(service.clear_view, pid, "sideways", None) == "invalid_drawing"
    assert service.list(pid).drawings == [kept] and service.list(pid).unreadable_drawings == 0
    with service.projects._connect() as db:
        assert db.execute("SELECT count(*) FROM drawing_views").fetchone() == (0,)


def test_a_drawing_deleted_right_after_its_upload_is_named(service, monkeypatch):
    pid = project(service)
    publish = service._publish

    def delete_after(*args):
        publish(*args)
        service.delete(pid, digest(PNG))

    monkeypatch.setattr(service, "_publish", delete_after)
    assert code(keep, service, pid) == "not_found"


def test_a_damaged_project_id_names_no_other_place(service, folder):
    pid = project(service)
    keep(service, pid)
    age(service)
    victim = folder.parent / "victim"
    victim.mkdir()
    (victim / digest(PNG)[7:]).write_bytes(b"not ours")
    (folder.parent / "empty").mkdir()
    db = sqlite3.connect(folder / "projects.sqlite")  # Without the check for foreign keys.
    for name in ("../../victim", "../../empty", str(victim), str(uuid4()), b"\xff"):
        for state in ("kept", "saving", "deleting"):
            sha256 = digest(PNG + state.encode()) if state != "deleting" else digest(PNG)
            db.execute(
                "INSERT INTO drawings SELECT CAST(? AS TEXT),?,?,name,media_type,size_bytes,"
                "added_at,last_used_at FROM drawings WHERE project_id=?",
                (name, sha256, state, str(pid)),
            )
    db.commit()
    db.close()
    service.clear_left()
    assert [p.read_bytes() for p in victim.iterdir()] == [b"not ours"]
    assert (folder.parent / "empty").is_dir()
    assert [d.project_id for d in service.delete_unused().drawings] == [pid]
    assert code(service._folder, "../../victim") == "unsafe_folder"


def test_a_failed_second_upload_does_not_harm_the_kept_drawing(service):
    pid = project(service)
    kept = keep(service, pid)
    incoming = service.receive(pid, digest(PNG), "b.png")
    incoming.write(PNG[:50])
    incoming.close()
    assert service.list(pid).drawings == [kept] and files(service) == [digest(PNG)[7:]]


def test_no_drawing_inside_a_git_checkout(folder):
    folder.mkdir()
    (folder.parent / ".git").mkdir()
    service = DrawingService(ProjectService(folder))
    pid = project(service)
    assert code(keep, service, pid) == "unsuitable_folder"
    assert not service.root.exists() and service.list(pid).drawings == []


def test_missing_and_damaged_files_are_named(service):
    pid = project(service)
    keep(service, pid)
    path = service._path(str(pid), digest(PNG))
    path.write_bytes(PNG[:-1] + b"X")  # Same size, so only reading finds it.
    assert service.list(pid).drawings[0].file == "ok"
    assert code(service.open, pid, digest(PNG)) == "drawing_damaged"
    path.write_bytes(PNG[:-1])
    assert service.list(pid).drawings[0].file == "damaged"
    path.unlink()
    assert service.list(pid).drawings[0].file == "missing"
    assert code(service.open, pid, digest(PNG)) == "drawing_missing"
    path.write_bytes(b"damaged")
    assert keep(service, pid).file == "ok" and path.read_bytes() == PNG


def test_places_in_views_and_two_windows(service):
    pid = project(service)
    keep(service, pid)
    keep(service, pid, JPEG)
    left = place(service, pid, "left", mm_per_pixel=2.5, position_mm=(10, -5), quarter_turns=3)
    right = place(service, pid, "right")
    assert (left.version, left.mm_per_pixel, right.mm_per_pixel) == (1, 2.5, None)
    found = service.list(pid)
    assert found.views == [left, right]
    assert [(d.views, d.state) for d in found.drawings] == [
        (["left", "right"], "placed"),
        ([], "recent"),
    ]
    moved = place(service, pid, "left", expected=1, mm_per_pixel=3)
    assert moved.version == 2
    for stale in (1, None):
        assert code(place, service, pid, "left", expected=stale) == "stale_version"
    assert code(service.clear_view, pid, "left", 1) == "stale_version"
    assert code(place, service, pid, "top", WEBP) == "not_found"
    assert [v.view for v in service.clear_view(pid, "left", 2).views] == ["right"]
    # A version never comes back, so a window with an old one is still refused.
    assert place(service, pid, "left", JPEG).version == 4
    assert code(place, service, pid, "left", expected=2) == "stale_version"


def test_a_drawing_that_leaves_its_view_stays_another_day(service):
    pid = project(service)
    keep(service, pid)
    keep(service, pid, JPEG)
    place(service, pid)
    age(service)
    states = {d.sha256: d.state for d in service.list(pid).drawings}
    assert states == {digest(PNG): "placed", digest(JPEG): "unused"}
    place(service, pid, data=JPEG, expected=1)
    states = {d.sha256: d.state for d in service.list(pid).drawings}
    assert states == {digest(PNG): "recent", digest(JPEG): "placed"}


def test_an_outline_of_any_saved_revision_protects_its_drawing(service):
    pid = project(service)
    keep(service, pid)
    keep(service, pid, JPEG)
    _, outline = draw_outline(service, pid, 0)
    submit(service, pid, 1, "remove_outline", {"outline_id": outline})
    age(service)
    drawing = service.list(pid).drawings[0]
    assert drawing.state == "in_use"
    assert [o.model_dump() for o in drawing.outlines] == [
        {"slug": "front-line", "latest_revision": 1, "current": False}
    ]
    gone = service.delete_unused(pid)
    assert [d.sha256 for d in gone.drawings] == [digest(JPEG)]
    assert gone.freed_bytes == len(JPEG) and not gone.drawings[0].delete_pending
    assert files(service) == [digest(PNG)[7:]]
    # The service that is already running sees a new revision too.
    draw_outline(service, pid, 2, slug="second-line")
    assert [o.current for o in service.list(pid).drawings[0].outlines] == [False, True]


def test_an_unreadable_revision_protects_every_drawing(service, folder):
    pid = project(service)
    keep(service, pid)
    age(service)
    with service.projects._connect() as db:
        db.execute("UPDATE revision_data SET sha256='0'")
    fresh = DrawingService(ProjectService(folder))
    assert fresh.list(pid).unreadable_revisions == [0]
    assert fresh.delete_unused().drawings == [] and len(files(fresh)) == 1
    assert code(fresh.delete, pid, digest(PNG)) == "drawing_in_use"
    assert not fresh.delete(pid, digest(PNG), in_use=True).delete_pending


def test_one_damaged_record_does_not_hide_the_others(service):
    pid = project(service)
    keep(service, pid)
    keep(service, pid, JPEG)
    keep(service, pid, WEBP)
    place(service, pid, "left", WEBP)
    with service.projects._connect() as db:
        db.execute("UPDATE drawings SET name=x'ff',size_bytes='x' WHERE sha256=?", (digest(PNG),))
        db.execute("UPDATE drawing_views SET place='{'")
    found = service.list(pid)
    assert [d.sha256 for d in found.drawings] == [digest(JPEG), digest(WEBP)]
    assert found.unreadable_drawings == 1 and found.views == []
    assert found.drawings[1].state == "placed"
    assert service.storage(JobService(service.projects)).drawings_recent.count == 1


def test_a_time_that_is_unreadable_or_in_the_future_counts_as_recent(service):
    pid = project(service)
    keep(service, pid)
    for value in ("", "yesterday", "2020-01-01T00:00:00", "9999-01-01T00:00:00+00:00"):
        with service.projects._connect() as db:
            db.execute("UPDATE drawings SET last_used_at=?", (value,))
        assert service.list(pid).drawings[0].state == "recent"
        assert service.delete_unused().drawings == []


def test_a_person_can_delete_a_drawing_in_use_after_confirming(service):
    pid = project(service)
    keep(service, pid)
    place(service, pid)
    assert code(service.delete, pid, digest(PNG)) == "drawing_in_use"
    gone = service.delete(pid, digest(PNG), in_use=True)
    assert not gone.delete_pending and files(service) == []
    assert not (service.root / str(pid)).exists()
    assert service.list(pid).drawings == [] == service.list(pid).views
    assert code(service.delete, pid, digest(PNG)) == "not_found"
    keep(service, pid)
    assert place(service, pid).version == 3


def test_a_held_file_goes_at_the_next_start(service, folder, monkeypatch):
    pid = project(service)
    keep(service, pid)
    real = Path.unlink

    def held(path, missing_ok=False):
        if path.name == digest(PNG)[7:]:
            raise PermissionError("in use")
        real(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", held)
    monkeypatch.setattr(DrawingService._finish, "__defaults__", ((0, 0), lambda _: None))
    assert service.delete(pid, digest(PNG)).delete_pending
    assert service.list(pid).drawings == [] and len(files(service)) == 1
    monkeypatch.undo()
    fresh = DrawingService(ProjectService(folder))
    fresh.clear_left()
    assert files(fresh) == []


def test_a_drawing_kept_again_during_its_deletion_stays(service):
    pid = project(service)
    keep(service, pid)
    with service.projects._connect() as db:
        row = service._row(db, str(pid), digest(PNG))
        service._mark(db, str(pid), row)
    keep(service, pid)
    service._finish(str(pid), row)
    service.clear_left()
    assert service.list(pid).drawings[0].file == "ok"


def test_a_start_clears_only_old_uploads(service):
    pid = project(service)
    keep(service, pid, JPEG)
    fresh = service.receive(pid, digest(WEBP), "running.webp")
    fresh.write(WEBP)
    old = service.receive(pid, digest(PNG), "crashed.png")
    old.write(PNG)
    old._stream.close()
    second = service.receive(pid, digest(JPEG), "again.jpg")
    second._stream.close()
    foreign = service.root / str(pid) / "notes.txt"
    foreign.write_text("not ours")
    for path in (old.path, second.path, foreign):
        os.utime(path, (time.time() - 90000,) * 2)
    with service.projects._connect() as db:
        db.execute("UPDATE drawings SET added_at='2020-01-01T00:00:00+00:00' WHERE name LIKE 'c%'")
    service.clear_left()
    assert files(service) == sorted([digest(JPEG)[7:], fresh.path.name, "notes.txt"])
    with service.projects._connect() as db:
        saving = db.execute("SELECT name FROM drawings WHERE state='saving'").fetchall()
    assert saving == [("running.webp",)]
    fresh.finish()
    fresh.close()
    assert len(service.list(pid).drawings) == 2


@pytest.mark.skipif(sys.platform == "win32", reason="Links need extra rights there")
def test_links_are_not_followed(service, folder):
    pid = project(service)
    keep(service, pid)
    outside = folder.parent / "outside"
    (service.root / str(pid)).rename(outside)
    (service.root / str(pid)).symlink_to(outside, target_is_directory=True)
    assert service.list(pid).drawings[0].file == "missing"
    assert code(keep, service, pid, JPEG) == "unsafe_folder"
    assert service.delete(pid, digest(PNG)).delete_pending
    assert len(list(outside.iterdir())) == 1


def test_settings_start_with_on_load_and_notice_another_window(service):
    assert service.settings().model_dump() == {"keep_drawings": "on_load", "version": 0}
    changed = service.change_settings(SetSettings(keep_drawings="on_request", expected_version=0))
    assert changed.model_dump() == {"keep_drawings": "on_request", "version": 1}
    repeated = SetSettings(keep_drawings="on_request", expected_version=0)
    assert service.change_settings(repeated) == changed
    stale = SetSettings(keep_drawings="on_load", expected_version=0)
    assert code(service.change_settings, stale) == "stale_version"


def test_storage_adds_up(service):
    first, second = project(service), project(service, "Second")
    keep(service, first)
    keep(service, first, JPEG)
    keep(service, second, WEBP)
    age(service)
    place(service, first)
    keep(service, second, PNG)
    found = service.storage(JobService(service.projects))
    assert found.drawings_in_use.count == 0
    assert found.drawings_placed.model_dump() == {"count": 1, "size_bytes": len(PNG)}
    assert found.drawings_recent.model_dump() == {"count": 1, "size_bytes": len(PNG)}
    assert found.drawings_unused.size_bytes == len(JPEG) + len(WEBP)
    by_name = {p.name: p for p in found.projects}
    assert by_name["Drawn"].drawings_unused.size_bytes == len(JPEG)
    assert by_name["Second"].drawings_recent.count == 1
    assert found.database_bytes > 0 and found.free_bytes > 0
    assert len(service.delete_unused().drawings) == 2


def test_an_older_store_gets_the_tables_and_keeps_its_contents(service, folder):
    pid = project(service)
    draw_outline(service, pid, 0)
    before = service.projects.get_project(pid)
    db = sqlite3.connect(folder / "projects.sqlite")
    for table in ("settings", "drawings", "drawing_views"):
        db.execute(f"DROP TABLE {table}")
    db.commit()
    db.close()
    opened = DrawingService(ProjectService(folder))
    assert opened.projects.get_project(pid) == before
    assert opened.list(pid).drawings == [] and keep(opened, pid).state == "in_use"
