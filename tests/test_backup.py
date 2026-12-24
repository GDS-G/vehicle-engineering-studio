"""Backup and restore of real stores, including interrupted runs and hostile files."""

import errno
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ves import backup as module
from ves.api import create_app
from ves.backup import create_backup, restore_backup, verify_backup
from ves.contracts import Command, CreateProject, JobRequest, PlaceDrawing
from ves.drawings import DrawingService
from ves.jobs import JOB_TYPES, JobRunner, JobService
from ves.service import ArtifactStore, DomainError, ProjectService


def edit(service, project_id, base, operation="create_checkpoint", **args):
    return service.submit(
        Command.model_validate(
            {
                "schema_version": "1.2",
                "project_id": project_id,
                "base_revision": base,
                "idempotency_key": f"edit-{base}",
                "operation": operation,
                "args": args or {"label": "Checkpoint"},
            }
        )
    )


def queue(service, project_id, base, key, **params):
    request = {"project_id": project_id, "base_revision": base, "idempotency_key": key}
    return JobService(service).submit(
        JobRequest.model_validate({**request, "job_type": "mock", "params": params})
    )


class Store:
    """Two projects, one finished job with a file, one queued job and one unused file."""

    def __init__(self, root):
        self.root = root
        self.service = ProjectService(root)
        self.id, self.other = (
            self.service.create_project(CreateProject(name=k, creation_key=k)).project_id
            for k in ("first", "second")
        )
        for base in range(3):
            edit(self.service, self.id, base)
        self.job = queue(self.service, self.id, 3, "done")
        JobRunner(self.service, poll_s=0.02).run_until_idle()
        self.artifact = JobService(self.service).get(self.job.job_id).artifacts[0].artifact_id
        self.queued = queue(self.service, self.id, 3, "queued", checkpoint_label="Restored")
        self.unused = self.service.artifacts.put(b"unused").artifact_id

    def artifact_path(self):
        return self.root / "artifacts" / self.artifact.removeprefix("sha256:")

    def files(self):
        """The store as bytes, without the files SQLite changes while reading."""
        found = (p for p in self.root.rglob("*") if p.is_file())
        return {p: p.read_bytes() for p in found if p.suffix not in (".sqlite-shm", ".sqlite-wal")}

    def run_sql(self, statement, *values):
        db = sqlite3.connect(self.root / "projects.sqlite")
        with db:
            assert db.execute(statement, [str(v) for v in values]).rowcount
        db.close()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "projects")


@pytest.fixture
def saved(store, tmp_path):
    create_backup(store.root, tmp_path / "saved.zip")
    return tmp_path / "saved.zip"


def fails(code, call, *args):
    with pytest.raises(DomainError) as error:
        call(*args)
    assert error.value.code == code, error.value.message
    return error.value.message


def leftovers(folder):
    return [p.name for p in folder.iterdir() if ".partial-" in p.name]


def rewrite(source, target, change):
    """Copy a backup after change(entries), so its zip checksums are right again."""
    with zipfile.ZipFile(source) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    change(entries)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


def edit_manifest(entries, **changes):
    entries["manifest.json"] = json.dumps({**json.loads(entries["manifest.json"]), **changes})


def test_restored_store_is_complete_and_continues(store, saved, tmp_path):
    before = store.files()
    result = verify_backup(saved)
    assert (result["status"], result["projects"], result["revisions"]) == ("ok", 2, 5)
    assert (result["jobs"], result["artifacts"], result["damage"]) == (2, 1, [])
    restore_backup(saved, tmp_path / "restored")
    assert store.files() == before

    restored = ProjectService(tmp_path / "restored")
    for revision in range(4):
        old = store.service.get_project(store.id, revision)
        assert restored.get_project(store.id, revision) == old
    assert restored.list_projects() == store.service.list_projects()
    assert restored.list_revisions(store.id) == store.service.list_revisions(store.id)
    assert restored.artifacts.get(store.artifact) == store.service.artifacts.get(store.artifact)
    assert not restored.artifacts.exists(store.unused)
    assert edit(restored, store.id, 0).replayed  # Old retries are still known.
    JobRunner(restored, poll_s=0.02).run_until_idle()
    assert JobService(restored).get(store.queued.job_id).new_revision == 4
    assert store.service.get_project(store.id).revision == 3
    assert not leftovers(tmp_path)


def test_the_largest_job_file_is_served_and_restored(tmp_path, monkeypatch):
    """The vehicle build may deliver files of 64 MiB."""
    data = os.urandom(ArtifactStore.MAX)
    collect = JobRunner._collect

    def add_large_file(runner, output, limit):
        (output / "large.bin").write_bytes(data)
        return collect(runner, output, limit)

    monkeypatch.setattr(JobRunner, "_collect", add_large_file)
    kind = replace(JOB_TYPES["mock"], artifact_bytes=ArtifactStore.MAX)
    monkeypatch.setitem(JOB_TYPES, "mock", kind)
    service = ProjectService(tmp_path / "projects")
    project_id = service.create_project(CreateProject(name="L", creation_key="l")).project_id
    job = queue(service, project_id, 0, "large")
    JobRunner(service, poll_s=0.02).run_until_idle()
    create_backup(service.root, tmp_path / "large.zip")
    assert verify_backup(tmp_path / "large.zip")["status"] != "damaged"
    restore_backup(tmp_path / "large.zip", tmp_path / "restored")
    token = "t" * 32
    for root in (service.root, tmp_path / "restored"):
        with TestClient(create_app(root, token, run_jobs=False)) as client:
            client.headers["Authorization"] = f"Bearer {token}"
            reply = client.get(f"/v1/jobs/{job.job_id}/artifacts/large.bin")
            assert reply.status_code == 200 and reply.content == data


def test_backups_during_commits_and_jobs_are_consistent(store, tmp_path):
    JobRunner(store.service, poll_s=0.02).run_until_idle()
    stop, saved, errors = threading.Event(), threading.Event(), []

    def commits():
        service, base = ProjectService(store.root), 1
        try:
            edit(service, store.other, 0)
            while not stop.is_set():
                edit(service, store.other, base, "rollback", revision=0)
                base += 1
                saved.set()
                stop.wait(0.005)  # Without a pause the other writers hardly get the lock.
        except Exception as error:
            errors.append(error)
            saved.set()

    runner = JobRunner(store.service, poll_s=0.02)
    writer = threading.Thread(target=commits)
    runner.start()
    writer.start()
    results = []
    try:
        for number in range(6):
            # Six backups can be over before a slow machine has run the writer even once.
            saved.clear()
            assert saved.wait(60) and not errors
            queue(store.service, store.id, 4, f"busy-{number}")
            results.append(create_backup(store.root, tmp_path / f"{number}.zip"))
    finally:
        stop.set()
        writer.join()
        runner.stop()
    assert not errors
    revisions = [r["revisions"] for r in results]
    assert all(a < b for a, b in zip(revisions, revisions[1:], strict=False))
    for number, result in enumerate(results):
        assert verify_backup(tmp_path / f"{number}.zip")["revisions"] == result["revisions"]
    restore_backup(tmp_path / "5.zip", tmp_path / "restored")
    restored = ProjectService(tmp_path / "restored")
    head = restored.get_project(store.other).revision
    assert edit(restored, store.other, head, "rollback", revision=0).new_revision == head + 1


def test_a_save_does_not_wait_for_a_backup(store, tmp_path, monkeypatch):
    """The copy of the database is one long read. A save in the middle of such a read must pass."""
    copy = module.copy_database

    def save_meanwhile(source, target):
        reader = module.open_database(source, "mode=ro")
        try:
            reader.execute("BEGIN")
            before = reader.execute("SELECT count(*) FROM revision_data").fetchone()
            edit(store.service, store.other, 0)  # Would end as store_busy after 10 s.
            assert reader.execute("SELECT count(*) FROM revision_data").fetchone() == before
        finally:
            reader.close()
        copy(source, target)

    monkeypatch.setattr(module, "copy_database", save_meanwhile)
    monkeypatch.setattr("ves.service.LOCK_TIMEOUT_S", 1)
    assert create_backup(store.root, tmp_path / "a.zip")["revisions"] == 6


def test_backup_never_replaces_or_enters_anything(store, saved, tmp_path):
    before = saved.read_bytes()
    fails("output_path", create_backup, store.root, saved)
    assert saved.read_bytes() == before
    fails("output_path", create_backup, store.root, store.root / "inside.zip")
    fails("output_path", create_backup, store.root, tmp_path / "missing" / "a.zip")
    fails("not_found", create_backup, tmp_path / "nothing", tmp_path / "a.zip")
    assert not (tmp_path / "nothing").exists() and not leftovers(tmp_path)


def test_a_target_that_appears_during_the_backup_is_kept(store, tmp_path, monkeypatch):
    target, publish = tmp_path / "a.zip", module.publish_file

    def late(source, name):
        target.write_text("other")
        publish(source, name)

    monkeypatch.setattr(module, "publish_file", late)
    fails("output_path", create_backup, store.root, target)
    assert target.read_text() == "other" and not leftovers(tmp_path)


@pytest.mark.skipif(os.name == "nt", reason="Windows renames without hard links")
def test_backup_to_a_disk_without_hard_links(store, tmp_path, monkeypatch):
    def refuse(*_):
        raise PermissionError(errno.EPERM, "No hard links")

    create = module.create_backup
    monkeypatch.setattr(module.os, "link", refuse)
    create(store.root, tmp_path / "a.zip")
    fails("output_path", create, store.root, tmp_path / "a.zip")
    assert verify_backup(tmp_path / "a.zip")["status"] == "ok" and not leftovers(tmp_path)


def test_restore_needs_a_new_or_empty_folder(store, saved, tmp_path):
    before = store.files()
    full = tmp_path / "full"
    full.mkdir()
    (full / "note.txt").write_text("keep")
    fails("output_path", restore_backup, saved, full)
    fails("output_path", restore_backup, saved, full / "note.txt")
    fails("output_path", restore_backup, saved, store.root)
    fails("output_path", restore_backup, saved, store.root / "inside")
    fails("output_path", restore_backup, saved, tmp_path / "missing" / "new")
    assert (full / "note.txt").read_text() == "keep" and store.files() == before
    empty = tmp_path / "empty"
    empty.mkdir()
    restore_backup(saved, empty)
    assert ProjectService(empty).get_project(store.id).revision == 3
    assert not leftovers(tmp_path)


KILL = """
import os, sys
from pathlib import Path
from ves import backup
def die(*_):
    os._exit(9)
setattr(backup, sys.argv[1], die)
source, target = map(Path, sys.argv[3:])
getattr(backup, sys.argv[2])(source, target)
"""


@pytest.mark.parametrize("step", ["examine", "add", "read_files", "publish_file"])
def test_killed_backup_leaves_no_backup(store, tmp_path, step):
    before, target = store.files(), tmp_path / "a.zip"
    command = [sys.executable, "-c", KILL, step, "create_backup", store.root, target]
    assert subprocess.run(command, check=False).returncode == 9
    assert not target.exists() and leftovers(tmp_path) and store.files() == before
    create_backup(store.root, target)
    assert verify_backup(target)["status"] == "ok"


@pytest.mark.parametrize("step", ["read_files", "check_contents"])
def test_killed_restore_leaves_no_store(store, saved, tmp_path, step):
    target = tmp_path / "restored"
    command = [sys.executable, "-c", KILL, step, "restore_backup", saved, target]
    assert subprocess.run(command, check=False).returncode == 9
    assert not target.exists() and leftovers(tmp_path)
    restore_backup(saved, target)
    assert ProjectService(target).get_project(store.id).revision == 3


def disk_full(*_, **__):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_full_disk_leaves_nothing_behind(store, saved, tmp_path, monkeypatch):
    before = store.files()
    with monkeypatch.context() as patch:
        patch.setattr(zipfile.ZipFile, "writestr", disk_full)
        fails("no_space", create_backup, store.root, tmp_path / "a.zip")
    with monkeypatch.context() as patch:
        patch.setattr(module, "copy_entry", disk_full)
        fails("no_space", restore_backup, saved, tmp_path / "restored")
    usage = shutil.disk_usage(tmp_path)._replace(free=10)
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _: usage)
    fails("no_space", restore_backup, saved, tmp_path / "restored")
    fails("no_space", verify_backup, saved)
    assert {p.name for p in tmp_path.iterdir()} == {"projects", "saved.zip"}
    assert store.files() == before


@pytest.mark.skipif(sys.platform != "linux", reason="Uses a Linux file size limit")
@pytest.mark.parametrize("limit,stopped", [(20_000, "projects.sqlite"), (500_000, "backup.zip")])
def test_write_limit_during_a_real_backup(store, tmp_path, limit, stopped):
    """The system refuses the write itself, first in the database copy and then in the zip."""
    large = store.service.artifacts.put(os.urandom(1_000_000))
    listed = [{"name": "large", "artifact_id": large.artifact_id, "size_bytes": large.size_bytes}]
    store.run_sql("UPDATE jobs SET artifacts=? WHERE id=?", json.dumps(listed), store.job.job_id)
    size = (store.root / "projects.sqlite").stat().st_size
    assert (size > limit) == (stopped == "projects.sqlite")
    code = (
        "import resource, sys; from ves.cli import main;"
        f"resource.setrlimit(resource.RLIMIT_FSIZE, ({limit}, {limit})); sys.exit(main())"
    )
    command = [sys.executable, "-c", code, "--data-dir", store.root, "backup", tmp_path / "a.zip"]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 1
    assert json.loads(result.stderr)["error"]["code"] in ("no_space", "store_error")
    assert {p.name for p in tmp_path.iterdir()} == {"projects"}


def contents(path):
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_truncated_and_changed_backups_are_never_taken_for_good(saved, tmp_path):
    data, good, bad = saved.read_bytes(), contents(saved), tmp_path / "bad.zip"
    step = len(data) // 60
    for size in range(0, len(data), step):
        bad.write_bytes(data[:size])
        fails("backup_invalid", verify_backup, bad)
        fails("backup_invalid", restore_backup, bad, tmp_path / "restored")
    refused = 0
    for position in (*range(0, len(data), step), *range(len(data) - 22, len(data))):
        changed = bytearray(data)
        changed[position] ^= 0xFF
        bad.write_bytes(changed)
        try:
            verify_backup(bad)
        except DomainError as error:
            assert error.code == "backup_invalid", error.message
            refused += 1
        else:  # Zip has fields that do not matter, such as file times.
            assert contents(bad) == good
    assert refused > 30
    assert {p.name for p in tmp_path.iterdir()} == {"projects", "saved.zip", "bad.zip"}


def test_unsafe_names_are_refused_before_writing(saved, tmp_path):
    names = ("../evil", "/evil", "C:/evil", "..\\evil", "artifacts/../../evil", "artifacts/x", "a/")
    for name in names:
        rewrite(saved, tmp_path / "bad.zip", lambda e, n=name: e.update({n: b"evil"}))
        fails("backup_invalid", verify_backup, tmp_path / "bad.zip")
        fails("backup_invalid", restore_backup, tmp_path / "bad.zip", tmp_path / "restored")

    def name_in_manifest(entries):
        listed = json.loads(entries["manifest.json"])["artifacts"]
        entries["artifacts/../../evil"] = b"evil"
        edit_manifest(entries, artifacts=[*listed, {"sha256": "../../evil", "size_bytes": 4}])

    rewrite(saved, tmp_path / "bad.zip", name_in_manifest)
    fails("backup_invalid", restore_backup, tmp_path / "bad.zip", tmp_path / "restored")
    assert {p.name for p in tmp_path.iterdir()} == {"projects", "saved.zip", "bad.zip"}


def test_zip_with_a_repeated_name_or_a_false_size_is_refused(saved, tmp_path):
    bad = tmp_path / "bad.zip"
    shutil.copy(saved, bad)
    with zipfile.ZipFile(bad, "a") as archive, pytest.warns(UserWarning, match="Duplicate"):
        archive.writestr("projects.sqlite", b"other")
    assert "twice" in fails("backup_invalid", verify_backup, bad)

    def grow(entries):
        name = next(n for n in entries if n.startswith("artifacts/"))
        entries[name] = bytes(200 * 1024 * 1024)  # Compresses to 200 KB.

    rewrite(saved, bad, grow)
    assert bad.stat().st_size < 1024 * 1024
    assert "wrong size" in fails("backup_invalid", restore_backup, bad, tmp_path / "restored")

    def claim(entries):
        grow(entries)
        listed = json.loads(entries["manifest.json"])["artifacts"]
        edit_manifest(entries, artifacts=[{**listed[0], "size_bytes": 200 * 1024 * 1024}])

    rewrite(saved, bad, claim)
    assert "wrong size" in fails("backup_invalid", restore_backup, bad, tmp_path / "restored")


def test_changed_contents_with_valid_checksums_are_refused(store, saved, tmp_path):
    bad = tmp_path / "bad.zip"
    artifact = f"artifacts/{store.artifact.removeprefix('sha256:')}"

    def same_size(name):
        def change(entries):
            entries[name] = entries[name][:-1] + bytes([entries[name][-1] ^ 1])

        return change

    changes = {
        "failed its digest": [same_size(artifact), same_size("projects.sqlite")],
        "not the ones in the manifest": [
            lambda e: e.pop(artifact),
            lambda e: e.pop("projects.sqlite"),
            lambda e: edit_manifest(e, revisions=4),
            lambda e: (e.pop(artifact), edit_manifest(e, projects=1, artifacts=[])),
        ],
        "names damage": [
            lambda e: (e.pop(artifact), edit_manifest(e, artifacts=[])),
            lambda e: edit_manifest(e, damage=["project x"]),
        ],
        "manifest": [
            lambda e: e.pop("manifest.json"),
            lambda e: e.update({"manifest.json": b"{"}),
            lambda e: e.update({"manifest.json": b"[]"}),
            lambda e: edit_manifest(e, extra=1),
        ],
    }
    for expected, group in changes.items():
        for change in group:
            rewrite(saved, bad, change)
            assert expected in fails("backup_invalid", verify_backup, bad)
    for name in ("format_version", "store_version"):
        rewrite(saved, bad, lambda e, n=name: edit_manifest(e, **{n: 9}))
        fails("unsupported_backup", verify_backup, bad)


def test_damaged_store_is_refused_or_saved_with_its_damage(store, tmp_path):
    store.artifact_path().write_bytes(b"changed")
    store.run_sql("UPDATE revision_data SET sha256='0' WHERE project_id=? AND revision=1", store.id)
    store.run_sql("DELETE FROM revision_data WHERE project_id=? AND revision=2", store.id)
    target, restored = tmp_path / "a.zip", tmp_path / "restored"
    expected = [
        f"project {store.id} revision 1 cannot be read",
        f"project {store.id} has no revision before 3",
        f"artifact {store.artifact} is missing or damaged, used by job {store.job.job_id}",
    ]
    message = fails("store_damaged", create_backup, store.root, target)
    assert all(item in message for item in expected) and not target.exists()
    result = create_backup(store.root, target, True)
    assert (result["status"], result["damage"]) == ("damaged", expected)
    assert verify_backup(target)["damage"] == expected
    assert expected[0] in fails("store_damaged", restore_backup, target, restored)
    assert not restored.exists()
    assert restore_backup(target, restored, True)["damage"] == expected
    service = ProjectService(restored)
    assert service.get_project(store.id).revision == 3
    fails("revision_corrupt", service.get_project, store.id, 1)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE projects SET revision=9",
        "UPDATE projects SET revision=9223372036854775807",
        "UPDATE projects SET revision='x'",
        "UPDATE jobs SET artifacts='[{}]'",
        "UPDATE revision_data SET data='text' WHERE revision=1",
        "UPDATE revision_data SET revision=7 WHERE revision=3",
        "DELETE FROM revision_data",
        "DELETE FROM projects",
    ],
)
def test_each_kind_of_database_damage_is_named(store, tmp_path, statement):
    store.run_sql(statement)
    fails("store_damaged", create_backup, store.root, tmp_path / "a.zip")
    result = create_backup(store.root, tmp_path / "a.zip", True)
    assert result["damage"] and verify_backup(tmp_path / "a.zip")["damage"] == result["damage"]


@pytest.mark.parametrize(
    "change",
    [
        "params='{'",
        "params='[]'",
        "params=CAST(x'22ff22' AS TEXT)",
        "status='lost'",
        "status=x'00'",
        "report='x'",
        "error='{}'",
        "attempts='many'",
        "node_id='Not A Slug'",
        "id='not-a-uuid'",
        "id=CAST(x'6ff62d' AS TEXT)",
        """params='{"a":"\\ud800"}'""",
        """report='{"a":"\\ud800"}'""",
    ],
)
def test_a_job_that_cannot_be_listed_is_named(store, tmp_path, change):
    store.run_sql(f"UPDATE jobs SET {change} WHERE id=?", store.job.job_id)
    with pytest.raises((DomainError, ValueError, sqlite3.OperationalError)):
        for job in JobService(store.service).list(store.id):
            job.model_dump_json()  # The REST reply needs this too.
    target, restored = tmp_path / "a.zip", tmp_path / "restored"
    names = {"id='not-a-uuid'": "not-a-uuid", "id=CAST(x'6ff62d' AS TEXT)": "o\\xf6-"}
    name = names.get(change, store.job.job_id)
    assert f"job {name} cannot be read" in fails("store_damaged", create_backup, store.root, target)
    # The rest is saved, with the file of the damaged job.
    result = create_backup(store.root, target, True)
    assert result["damage"] == [f"job {name} cannot be read"] and result["artifacts"] == 1
    assert verify_backup(target)["damage"] == result["damage"]
    restore_backup(target, restored, True)
    assert JobService(ProjectService(restored)).get(store.queued.job_id).status == "queued"


def test_a_file_list_that_is_not_text_loses_only_that_job(store, tmp_path):
    change = "artifacts=CAST(x'5bff5d' AS TEXT)"
    store.run_sql(f"UPDATE jobs SET {change} WHERE id=?", store.job.job_id)
    target, restored = tmp_path / "a.zip", tmp_path / "restored"
    expected = [f"job {store.job.job_id} has an unreadable file list"]
    assert expected[0] in fails("store_damaged", create_backup, store.root, target)
    assert create_backup(store.root, target, True)["damage"] == expected
    assert verify_backup(target)["damage"] == expected
    restore_backup(target, restored, True)
    service = ProjectService(restored)
    assert service.get_project(store.id).revision == 3
    assert JobService(service).get(store.queued.job_id).status == "queued"


def test_damage_that_an_older_build_did_not_notice(store, tmp_path, monkeypatch):
    store.run_sql("UPDATE jobs SET status='lost' WHERE id=?", store.job.job_id)
    target, restored = tmp_path / "a.zip", tmp_path / "restored"
    with monkeypatch.context() as patch:
        patch.setattr(module, "readable_job", lambda *_: True)
        assert create_backup(store.root, target)["status"] == "ok"
    expected = [f"job {store.job.job_id} cannot be read"]
    result = verify_backup(target)
    assert (result["status"], result["damage"]) == ("damaged", expected)
    assert expected[0] in fails("store_damaged", restore_backup, target, restored)
    assert not restored.exists() and not leftovers(tmp_path)
    assert restore_backup(target, restored, True)["damage"] == expected
    assert ProjectService(restored).get_project(store.id).revision == 3


def test_unreadable_database_is_refused(store, tmp_path):
    path = store.root / "projects.sqlite"
    data = bytearray(path.read_bytes())
    data[4096:] = bytes(len(data) - 4096)
    path.write_bytes(data)
    for allowed in (False, True):
        with pytest.raises(DomainError):
            create_backup(store.root, tmp_path / "a.zip", allowed)
    assert {p.name for p in tmp_path.iterdir()} == {"projects"}


def test_older_store_is_not_upgraded_by_a_backup(store, tmp_path):
    db = sqlite3.connect(store.root / "projects.sqlite")
    db.execute("PRAGMA user_version=2")
    db.close()
    fails("unsupported_store", create_backup, store.root, tmp_path / "a.zip")
    db = sqlite3.connect(store.root / "projects.sqlite")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    db.close()


def test_first_version_3_stores_have_no_revision_log(store, tmp_path):
    db = sqlite3.connect(store.root / "projects.sqlite")
    db.execute("DROP TABLE revision_log")
    db.close()
    create_backup(store.root, tmp_path / "a.zip")
    restore_backup(tmp_path / "a.zip", tmp_path / "restored")
    assert len(ProjectService(tmp_path / "restored").list_revisions(store.id)) == 4


def test_commands(store, tmp_path):
    def ves(*args):
        command = [sys.executable, "-m", "ves.cli", "--data-dir", store.root, *args]
        return subprocess.run(command, capture_output=True, text=True, check=False)

    folder = tmp_path / "with space #1 %20"
    folder.mkdir()
    target = folder / "a.zip"
    assert json.loads(ves("backup", target).stdout)["status"] == "ok"
    assert json.loads(ves("verify-backup", target).stdout)["revisions"] == 5
    assert json.loads(ves("restore", target, folder / "new").stdout)["jobs"] == 2
    again = ves("backup", target)
    assert again.returncode == 1 and json.loads(again.stderr)["error"]["code"] == "output_path"

    store.artifact_path().unlink()
    damaged = folder / "damaged.zip"
    assert ves("backup", damaged).returncode == 1
    assert ves("backup", damaged, "--allow-damaged").returncode == 0
    check = ves("verify-backup", damaged)
    assert check.returncode == 1 and json.loads(check.stdout)["status"] == "damaged"
    assert ves("restore", damaged, folder / "other").returncode == 1
    assert ves("restore", damaged, folder / "other", "--allow-damaged").returncode == 0


# --- Drawings ------------------------------------------------------------------------------------

PICTURES = [b"\x89PNG\r\n\x1a\n" + name * 200 for name in (b"front", b"side", b"spare")]


@pytest.fixture
def drawn():
    """A store with kept drawings, outside the checkout. Yields the store and an empty folder."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as path:
        store = Store(Path(path).resolve() / "projects")
        store.drawings = DrawingService(store.service)
        for data in PICTURES:
            keep_drawing(store, store.id, data)
        keep_drawing(store, store.other, PICTURES[0])
        change = PlaceDrawing(sha256=picture_id(PICTURES[0]), expected_version=None)
        store.drawings.place(store.id, "front", change)
        store.drawings.share(store.id, True)
        yield store, store.root.parent


def picture_id(data):
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def keep_drawing(store, project_id, data):
    incoming = store.drawings.receive(project_id, picture_id(data), "secret name.png")
    incoming.write(data)
    incoming.finish()
    incoming.close()


def picture_path(store, data, project_id=None):
    return store.root / "drawings" / str(project_id or store.id) / picture_id(data)[7:]


def test_drawings_come_back_with_their_places_but_not_shared(drawn):
    store, folder = drawn
    before = store.files()
    result = create_backup(store.root, folder / "a.zip")
    assert (result["drawings"], result["drawing_bytes"]) == (
        4,
        sum(map(len, [*PICTURES, PICTURES[0]])),
    )
    assert "drawings_left_out" not in result and verify_backup(folder / "a.zip")["drawings"] == 4
    restore_backup(folder / "a.zip", folder / "restored")
    assert store.files() == before
    restored = DrawingService(ProjectService(folder / "restored"))
    old, new = store.drawings.list(store.id), restored.list(store.id)
    assert old.ai_may_see and not new.ai_may_see
    assert new.drawings == old.drawings and new.views == old.views
    for data in PICTURES:
        _, file = restored.open(store.id, picture_id(data))
        assert b"".join(file) == data
        file.close()


def test_only_a_backup_with_drawings_needs_a_newer_build(drawn, saved):
    store, folder = drawn
    create_backup(store.root, folder / "a.zip")
    for path, version in ((folder / "a.zip", 2), (saved, 1)):
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        assert manifest["format_version"] == version and ("drawings" in manifest) == (version == 2)
    old = folder / "old.zip"
    rewrite(folder / "a.zip", old, lambda e: edit_manifest(e, format_version=1))
    fails("backup_invalid", verify_backup, old)


def test_a_backup_can_leave_the_drawings_out(drawn):
    store, folder = drawn
    result = create_backup(store.root, folder / "a.zip", leave_out_drawings=True)
    assert (result["drawings"], result["drawings_left_out"], result["status"]) == (0, 4, "ok")
    with zipfile.ZipFile(folder / "a.zip") as archive:
        assert b"secret name" not in archive.read("projects.sqlite")
        assert json.loads(archive.read("manifest.json"))["format_version"] == 1
    restore_backup(folder / "a.zip", folder / "restored")
    found = DrawingService(ProjectService(folder / "restored")).list(store.id)
    assert found.drawings == [] == found.views
    assert len(store.drawings.list(store.id).drawings) == 3


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_a_lost_drawing_is_named(drawn, damage):
    store, folder = drawn
    path = picture_path(store, PICTURES[1])
    path.unlink() if damage == "missing" else path.write_bytes(PICTURES[2])
    message = fails("store_damaged", create_backup, store.root, folder / "a.zip")
    assert picture_id(PICTURES[1]) in message and str(store.id) in message
    result = create_backup(store.root, folder / "a.zip", allow_damaged=True)
    assert result["drawings"] == 3 and len(result["damage"]) == 1
    assert verify_backup(folder / "a.zip")["status"] == "damaged"
    restore_backup(folder / "a.zip", folder / "restored", allow_damaged=True)
    found = DrawingService(ProjectService(folder / "restored")).list(store.id)
    assert [d.file for d in found.drawings] == ["ok", "missing", "ok"]


def test_a_drawing_deleted_during_a_backup_is_no_damage(drawn, monkeypatch):
    store, folder = drawn
    real = module.examine

    def delete_after(path):
        found = real(path)
        monkeypatch.setattr(module, "examine", real)
        store.drawings.delete(store.id, picture_id(PICTURES[0]), in_use=True)
        return found

    monkeypatch.setattr(module, "examine", delete_after)
    result = create_backup(store.root, folder / "a.zip")
    assert (result["status"], result["drawings"]) == ("ok", 3)
    restore_backup(folder / "a.zip", folder / "restored")
    found = DrawingService(ProjectService(folder / "restored")).list(store.id)
    assert [d.file for d in found.drawings] == ["ok", "ok"] and found.views == []


def test_unfinished_uploads_and_deletions_stay_out_of_a_backup(drawn):
    store, folder = drawn
    store.drawings.receive(store.id, picture_id(b"new"), "new.png")._stream.close()
    store.run_sql(
        "UPDATE drawings SET state='deleting' WHERE sha256=? AND project_id=?",
        picture_id(PICTURES[2]),
        store.id,
    )
    assert create_backup(store.root, folder / "a.zip")["drawings"] == 3
    restore_backup(folder / "a.zip", folder / "restored")
    db = sqlite3.connect(folder / "restored" / "projects.sqlite")
    assert db.execute("SELECT DISTINCT state FROM drawings").fetchall() == [("kept",)]
    db.close()


@pytest.mark.parametrize("leave_out", [False, True])
def test_names_of_deleted_drawings_are_in_no_backup(monkeypatch, leave_out):
    """Some SQLite builds leave deleted text in the file unless they are told not to."""
    connect = sqlite3.connect

    def careless(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.execute("PRAGMA secure_delete=OFF")
        return db

    monkeypatch.setattr(sqlite3, "connect", careless)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as path:
        store = Store(Path(path).resolve() / "projects")
        store.drawings = DrawingService(store.service)
        pictures = [PICTURES[0] + str(n).encode() for n in range(30)]
        for data in pictures:
            keep_drawing(store, store.id, data)
        kept = pictures if leave_out else []
        for data in pictures[len(kept) // 2 :]:
            store.drawings.delete(store.id, picture_id(data))
        create_backup(store.root, store.root.parent / "a.zip", leave_out_drawings=leave_out)
        with zipfile.ZipFile(store.root.parent / "a.zip") as archive:
            assert b"secret name" not in archive.read("projects.sqlite")


def test_a_drawing_that_changes_while_it_is_copied_is_only_missing(drawn, monkeypatch):
    store, folder = drawn
    path = picture_path(store, PICTURES[1])

    class Changing(module.CheckedFile):
        def __iter__(self):
            if self.stream.name == str(path):
                path.write_bytes(b"x" * path.stat().st_size)
            return super().__iter__()

    monkeypatch.setattr(module, "CheckedFile", Changing)
    result = create_backup(store.root, folder / "a.zip", allow_damaged=True)
    assert result["drawings"] == 3 and picture_id(PICTURES[1]) in result["damage"][0]
    assert verify_backup(folder / "a.zip")["drawings"] == 3
    assert [p.name for p in folder.iterdir() if p.name.startswith(".")] == []


def test_a_restore_drops_records_that_a_start_would_act_on(drawn):
    store, folder = drawn
    create_backup(store.root, folder / "a.zip")
    (folder / "victim").mkdir()
    (folder / "victim" / picture_id(PICTURES[2])[7:]).write_bytes(b"not ours")

    def plant(entries):
        path = folder / "planted.sqlite"
        path.write_bytes(entries["projects.sqlite"])
        db = sqlite3.connect(path)
        for name, state in (
            ("../../victim", "deleting"),
            (str(store.other), "deleting"),
            ("../../kept", "kept"),
        ):
            db.execute(
                "INSERT INTO drawings SELECT ?,sha256,?,name,media_type,size_bytes,added_at,"
                "last_used_at FROM drawings WHERE project_id=? AND sha256=?",
                (name, state, str(store.id), picture_id(PICTURES[2])),
            )
        db.execute("INSERT INTO drawing_views VALUES ('../../victim','front',NULL,NULL,1)")
        db.commit()
        db.close()
        data = path.read_bytes()
        entries["projects.sqlite"] = data
        stored = {"sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}
        edit_manifest(entries, database=stored)

    rewrite(folder / "a.zip", folder / "bad.zip", plant)
    assert verify_backup(folder / "bad.zip")["status"] == "damaged"
    restore_backup(folder / "bad.zip", folder / "restored", allow_damaged=True)
    db = sqlite3.connect(folder / "restored" / "projects.sqlite")
    assert db.execute("SELECT DISTINCT state FROM drawings").fetchall() == [("kept",)]
    assert db.execute("SELECT count(*) FROM drawings").fetchone() == (4,)
    assert db.execute("SELECT project_id FROM drawing_views").fetchall() == [(str(store.id),)]
    db.close()
    DrawingService(ProjectService(folder / "restored")).clear_left()
    assert [p.read_bytes() for p in (folder / "victim").iterdir()] == [b"not ours"]


def test_a_damaged_drawing_record_is_named_and_never_a_path(drawn):
    store, folder = drawn
    store.run_sql(
        "UPDATE drawings SET sha256='../../projects.sqlite' WHERE sha256=?", picture_id(PICTURES[1])
    )
    assert "drawing record" in fails("store_damaged", create_backup, store.root, folder / "a.zip")


def test_drawings_are_not_restored_into_a_git_checkout(drawn):
    store, folder = drawn
    create_backup(store.root, folder / "a.zip")
    create_backup(store.root, folder / "none.zip", leave_out_drawings=True)
    (folder / "checkout" / ".git").mkdir(parents=True)
    target = folder / "checkout" / "projects"
    fails("unsuitable_folder", restore_backup, folder / "a.zip", target)
    assert not target.exists() and leftovers(folder / "checkout") == []
    assert restore_backup(folder / "none.zip", target)["status"] == "ok"


def test_a_changed_drawing_in_a_backup_is_found(drawn):
    store, folder = drawn
    create_backup(store.root, folder / "a.zip")
    name = f"drawings/{store.id}/{picture_id(PICTURES[1])[7:]}"

    def change(entries):
        entries[name] = entries[name][:-1] + b"X"

    rewrite(folder / "a.zip", folder / "b.zip", change)
    assert "digest" in fails("backup_invalid", verify_backup, folder / "b.zip")
    rewrite(folder / "a.zip", folder / "c.zip", lambda e: e.pop(name))
    fails("backup_invalid", restore_backup, folder / "c.zip", folder / "restored")


def test_a_picture_that_no_project_keeps_is_refused(drawn):
    store, folder = drawn
    create_backup(store.root, folder / "a.zip")
    foreign = b"\x89PNG\r\n\x1a\nforeign"

    def add(entries):
        manifest = json.loads(entries["manifest.json"])
        stored = {"sha256": picture_id(foreign)[7:], "size_bytes": len(foreign)}
        manifest["drawings"].append({**stored, "project_id": str(store.id)})
        entries["manifest.json"] = json.dumps(manifest)
        entries[f"drawings/{store.id}/{stored['sha256']}"] = foreign

    rewrite(folder / "a.zip", folder / "b.zip", add)
    fails("backup_invalid", verify_backup, folder / "b.zip")


def test_a_backup_by_an_older_build_names_the_drawings_it_left_out(drawn):
    store, folder = drawn
    create_backup(store.root, folder / "a.zip")

    def as_older(entries):
        for name in [n for n in entries if n.startswith("drawings/")]:
            del entries[name]
        manifest = json.loads(entries["manifest.json"])
        del manifest["drawings"]
        entries["manifest.json"] = json.dumps({**manifest, "format_version": 1})

    rewrite(folder / "a.zip", folder / "old.zip", as_older)
    result = verify_backup(folder / "old.zip")
    assert result["status"] == "damaged" and len(result["damage"]) == 4
    fails("store_damaged", restore_backup, folder / "old.zip", folder / "restored")
    restore_backup(folder / "old.zip", folder / "restored", allow_damaged=True)


def test_the_command_can_leave_drawings_out(drawn):
    store, folder = drawn
    command = [sys.executable, "-m", "ves.cli", "--data-dir", store.root, "backup"]
    command += [folder / "a.zip", "--without-drawings"]
    done = subprocess.run(command, capture_output=True, text=True, check=True)
    assert json.loads(done.stdout)["drawings_left_out"] == 4
