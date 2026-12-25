import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ves.cad.fixtures import fixture_text
from ves.contracts import Command, CreateProject, VehicleSpec
from ves.jobs import JOB_TYPES, JobService
from ves.service import (
    ArtifactStore,
    CheckedFile,
    DomainError,
    ProjectService,
    read_revision,
    validation_reasons,
)


@pytest.fixture
def service(tmp_path):
    return ProjectService(tmp_path / "projects")


def project(service):
    return service.create_project(CreateProject(name="Fixture", creation_key="fixture"))


def checkpoint(project_id, base=0, key="checkpoint", **changes):
    return Command.model_validate(
        {
            "schema_version": "1.0",
            "project_id": str(project_id),
            "base_revision": base,
            "idempotency_key": key,
            "operation": "create_checkpoint",
            "args": {"label": "Before edit"},
            **changes,
        }
    )


def spec(**changes):
    fields = (
        "length_mm",
        "width_mm",
        "height_mm",
        "wheelbase_mm",
        "front_overhang_mm",
        "rear_overhang_mm",
        "track_mm",
        "rim_diameter_in",
    )
    return VehicleSpec.model_validate(
        {
            "vehicle_id": str(uuid4()),
            "name": "Synthetic planning fixture",
            "unknown_reasons": dict.fromkeys(fields, "Not supplied; planning only"),
            "provenance": "Synthetic test, not an approved vehicle",
            **changes,
        }
    )


def test_create_replay_and_conflict(service):
    original = project(service)
    service.submit(checkpoint(original.project_id))
    assert project(service) == original
    with pytest.raises(DomainError, match="different input") as error:
        service.create_project(CreateProject(name="Another", creation_key="fixture"))
    assert error.value.status == 409


def test_history_immutable_and_restart_replay(service):
    initial = project(service)
    command = checkpoint(initial.project_id)
    result = service.submit(command)
    assert result.new_revision == 1
    reopened = ProjectService(service.root)
    replay = reopened.submit(command)
    assert replay.replayed and replay.snapshot == result.snapshot
    assert reopened.get_project(initial.project_id).revision == 1
    assert reopened.get_project(initial.project_id, 0) == initial
    assert reopened.get_project(initial.project_id, 1).checkpoints[0].source_revision == 0


def test_stale_and_idempotency_conflict(service):
    initial = project(service)
    service.submit(checkpoint(initial.project_id))
    with pytest.raises(DomainError) as stale:
        service.submit(checkpoint(initial.project_id, key="another"))
    assert stale.value.code == "stale_revision"
    with pytest.raises(DomainError) as reused:
        service.submit(checkpoint(initial.project_id, base=1))
    assert reused.value.code == "idempotency_conflict"
    assert service.get_project(initial.project_id).revision == 1


def test_dry_run_does_not_write_or_reserve_key(service):
    initial = project(service)
    result = service.submit(checkpoint(initial.project_id, dry_run=True))
    assert result.status == "dry_run" and result.new_revision == 0
    assert result.snapshot == initial
    assert service.submit(checkpoint(initial.project_id)).new_revision == 1


def test_concurrent_writers_one_wins(service):
    initial = project(service)

    def attempt(number):
        try:
            return service.submit(checkpoint(initial.project_id, key=f"key-{number}")).status
        except DomainError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(attempt, range(2)))
    assert sorted(outcomes) == ["applied", "stale_revision"]
    assert service.get_project(initial.project_id).revision == 1


def test_concurrent_identical_retries_create_one_checkpoint(service):
    initial = project(service)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: service.submit(checkpoint(initial.project_id)), range(3)))
    assert sum(not r.replayed for r in results) == 1
    assert len({r.snapshot.checkpoints[0].checkpoint_id for r in results}) == 1


def test_vehicle_id_preserved_and_no_construction_status(service):
    initial = project(service)
    vehicle = spec(length_mm=4600, wheelbase_mm=2700)
    command = Command(
        project_id=initial.project_id,
        base_revision=0,
        idempotency_key="spec",
        operation="set_vehicle_spec",
        args=vehicle,
    )
    result = service.submit(command)
    assert result.snapshot.status == "draft"
    assert result.snapshot.vehicle_spec.track_mm is None
    with pytest.raises(DomainError, match="cannot be replaced"):
        service.submit(
            Command(
                project_id=initial.project_id,
                base_revision=1,
                idempotency_key="replace",
                operation="set_vehicle_spec",
                args=spec(),
            )
        )
    assert service.get_project(initial.project_id).revision == 1


@pytest.mark.parametrize(
    "change",
    [
        {"length_mm": float("nan")},
        {"width_mm": float("inf")},
        {"height_mm": -1},
        {"length_mm": 100, "wheelbase_mm": 101},
        {"unknown_reasons": {}},
        {"made_up": 1},
    ],
)
def test_invalid_dimensions_rejected(change):
    with pytest.raises(ValidationError):
        spec(**change)


def test_overhang_sum():
    assert (
        spec(
            length_mm=4600, wheelbase_mm=2700, front_overhang_mm=900, rear_overhang_mm=1000
        ).length_mm
        == 4600
    )


def sizes(length):
    return {
        "length_mm": length,
        "wheelbase_mm": 2700,
        "front_overhang_mm": 900,
        "rear_overhang_mm": 1000,
    }


TRACKS = {"front_track_mm": 1500, "rear_track_mm": 1520}


@pytest.mark.parametrize(
    "change",
    [
        {"construction": "ladder"},
        {"construction": "unibody", "body_type": "van"},
        TRACKS,
        {"rear_track_mm": 1520},
        sizes(4601),
        sizes(4599.5),
        {**sizes(4500.1), "wheelbase_mm": 2599.1},  # Not exactly 1 mm in binary.
    ],
)
def test_new_vehicle_details_need_schema_1_4(service, change):
    initial = project(service)

    def save(version, base, key, args):
        fields = {"operation": "set_vehicle_spec", "schema_version": version, "args": args}
        return service.submit(checkpoint(initial.project_id, base, key, **fields)).snapshot

    plain = spec().model_dump(mode="json")
    detailed = spec(vehicle_id=plain["vehicle_id"], **change).model_dump(mode="json")
    with pytest.raises(ValidationError, match="need schema_version 1.4"):
        save("1.3", 0, "old", detailed)
    saved = save("1.4", 0, "new", detailed)
    assert saved.schema_version == "1.4"
    assert service.get_project(initial.project_id) == saved
    assert saved.vehicle_spec.model_dump(mode="json") == detailed
    # Without the new details, older builds can read the project again.
    assert save("1.4", 1, "plain", plain).schema_version == "1.0"
    back = checkpoint(
        initial.project_id,
        2,
        "back",
        operation="rollback",
        schema_version="1.2",
        args={"revision": 1},
    )
    restored = service.submit(back).snapshot
    assert restored.schema_version == "1.4" and restored.vehicle_spec == saved.vehicle_spec


@pytest.mark.parametrize(
    "change",
    [
        {"tyre_diameter_mm": 640},
        {"tyre_width_mm": 205, "construction": "unibody"},
        # Sizes that do not fit together are saved. The check of the vehicle reports them.
        sizes(4601.1),
        sizes(4598.9),
        {"width_mm": 1510, **TRACKS},
        {"width_mm": 1510, "track_mm": 1520},
    ],
)
def test_tyres_and_sizes_that_disagree_need_schema_1_5(service, change):
    initial = project(service)

    def save(version, base, key, args):
        fields = {"operation": "set_vehicle_spec", "schema_version": version, "args": args}
        return service.submit(checkpoint(initial.project_id, base, key, **fields)).snapshot

    detailed = spec(**change).model_dump(mode="json")
    with pytest.raises(ValidationError, match="need schema_version 1.5"):
        save("1.4", 0, "old", detailed)
    saved = save("1.5", 0, "new", detailed)
    assert saved.schema_version == "1.5"
    assert service.get_project(initial.project_id) == saved
    assert saved.vehicle_spec.model_dump(mode="json") == detailed
    # Without them, older builds can read the project again.
    plain = spec(vehicle_id=detailed["vehicle_id"]).model_dump(mode="json")
    assert save("1.5", 1, "plain", plain).schema_version == "1.0"


def test_older_specs_keep_their_exact_content(service):
    old = spec(**sizes(4600.005), track_mm=1500).model_dump(mode="json")
    assert not {"construction", "body_type", "tyre_diameter_mm", "tyre_width_mm", *TRACKS} & set(
        old
    )
    initial = project(service)
    fields = {"operation": "set_vehicle_spec", "args": old}
    command = checkpoint(initial.project_id, **fields)
    assert service.submit(command).snapshot.schema_version == "1.0"
    assert service.submit(checkpoint(initial.project_id, **fields)).replayed


@pytest.mark.parametrize(
    "change",
    [
        {"construction": "monocoque"},
        {"body_type": "sedan"},
        {"track_mm": 1500, **TRACKS},
        {"track_mm": 1500, "front_track_mm": 1500},
        {"front_track_mm": 0},
        {"tyre_width_mm": 0},
        {"tyre_diameter_mm": 406.4, "rim_diameter_in": 16},
        {"length_mm": 2700, "wheelbase_mm": 2700},
    ],
)
def test_wrong_vehicle_details_are_refused(change):
    with pytest.raises(ValidationError):
        spec(**change)


def test_both_tracks_replace_the_single_one():
    reasons = dict(spec().unknown_reasons)
    del reasons["track_mm"]
    assert spec(unknown_reasons=reasons, **TRACKS).track_mm is None
    with pytest.raises(ValidationError, match="track_mm needs an explicit unknown reason"):
        spec(unknown_reasons=reasons, front_track_mm=1500)


def test_no_arbitrary_operations_or_schema(service):
    initial = project(service)
    for fields in ({"operation": "run_python"}, {"schema_version": "2.0"}, {"base_revision": True}):
        with pytest.raises(ValidationError):
            checkpoint(initial.project_id, **fields)


def test_wrong_argument_shape(service):
    with pytest.raises(ValidationError):
        checkpoint(project(service).project_id, operation="set_vehicle_spec")


def test_missing_project_and_revision(service):
    with pytest.raises(DomainError) as error:
        service.get_project(uuid4())
    assert error.value.status == 404
    with pytest.raises(DomainError):
        service.get_project(project(service).project_id, 99)


def test_future_store_version_rejected(service):
    with service._connect() as db:
        db.execute("PRAGMA user_version=99")
    with pytest.raises(DomainError, match="unsupported"):
        ProjectService(service.root)


def test_digest_store_repeat_and_tamper(tmp_path):
    store = ArtifactStore(tmp_path / "blobs")
    data = b"original CAD fixture bytes"
    artifact = store.put(data)
    assert artifact.sha256 == hashlib.sha256(data).hexdigest()
    assert store.put(data) == artifact
    assert store.get(artifact.artifact_id) == data
    (store.root / artifact.sha256).write_bytes(b"corrupt")
    with pytest.raises(DomainError, match="mismatch"):
        store.get(artifact.artifact_id)
    with pytest.raises(DomainError):
        store.put(data)


@pytest.mark.parametrize(
    "identifier", ["../project.json", "sha256:../escape", "sha256:" + "A" * 64]
)
def test_artifact_traversal_rejected(tmp_path, identifier):
    with pytest.raises(DomainError):
        ArtifactStore(tmp_path).get(identifier)


def test_artifact_size_bounded(tmp_path):
    store = ArtifactStore(tmp_path)
    with pytest.raises(DomainError):
        store.put(b"x" * (store.LIMIT + 1))
    assert not list(tmp_path.iterdir())


def edit(project_id, base, operation, args, key=None, version="1.2"):
    return Command.model_validate(
        {
            "schema_version": version,
            "project_id": str(project_id),
            "base_revision": base,
            "idempotency_key": key or f"edit-{base}",
            "operation": operation,
            "args": args,
        }
    )


def part(slug="bracket", revision=1, part_id=None, **changes):
    return {
        "part_id": part_id or str(uuid4()),
        "revision": revision,
        "slug": slug,
        "family": "fixture",
        "generator": "manual",
        "generator_version": "1",
        "geometry_kind": "cad",
        "unknown_reasons": {"bounds": "No solid yet", "mass_kg": "Not weighed"},
        "provenance": "Synthetic test part",
        **changes,
    }


OLD_TABLES = """
    CREATE TABLE projects (
        id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
        creation_key TEXT UNIQUE NOT NULL, create_request TEXT NOT NULL);
    CREATE TABLE revisions (
        project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
        snapshot TEXT NOT NULL, PRIMARY KEY(project_id, revision));
    CREATE TABLE receipts (
        project_id TEXT NOT NULL REFERENCES projects(id), key TEXT NOT NULL,
        request TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(project_id, key));
"""


def old_store(source, root, version):
    """Copy a store into the exact table and row layout that version 1 or 2 builds wrote."""
    root.mkdir()
    removed = ("graph", "assembly") if version == 1 else ("graph",)
    db = sqlite3.connect(root / "projects.sqlite")
    db.executescript(OLD_TABLES)
    with source._connect() as new:
        db.executemany(
            "INSERT INTO projects VALUES (?,?,?,?)", new.execute("SELECT * FROM projects")
        )
        snapshots = {}
        for pid, revision in new.execute("SELECT project_id,revision FROM revision_data"):
            value = json.loads(read_revision(new, pid, revision))
            assert not set(removed) & set(value)
            snapshots[pid, revision] = value
            db.execute("INSERT INTO revisions VALUES (?,?,?)", (pid, revision, json.dumps(value)))
        for pid, key, request, result in new.execute("SELECT * FROM receipts"):
            result = json.loads(result)
            result["snapshot"] = snapshots[pid, result["new_revision"]]
            db.execute(
                "INSERT INTO receipts VALUES (?,?,?,?)", (pid, key, request, json.dumps(result))
            )
    db.execute(f"PRAGMA user_version={version}")
    db.commit()
    db.close()


def store_version(root):
    db = sqlite3.connect(root / "projects.sqlite")
    try:
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master")}
        return db.execute("PRAGMA user_version").fetchone()[0], tables
    finally:
        db.close()


@pytest.mark.parametrize("version", [1, 2])
def test_old_stores_open_replay_and_continue(service, tmp_path, version):
    initial = project(service)
    pid = initial.project_id
    commands = [checkpoint(pid), checkpoint(pid, base=1, key="second")]
    definition = part()
    if version == 2:
        commands.append(edit(pid, 2, "define_part", definition, version="1.1"))
    expected = [service.submit(c).snapshot for c in commands]
    root = tmp_path / "old"
    old_store(service, root, version)

    opened = ProjectService(root)
    found, tables = store_version(root)
    assert found == 3 and "revisions" not in tables
    assert opened.get_project(pid, 0) == initial
    for command, snapshot in zip(commands, expected, strict=True):
        replay = opened.submit(command)
        assert replay.replayed and replay.snapshot == snapshot
        assert opened.get_project(pid, snapshot.revision) == snapshot
    assert project(opened) == initial
    with pytest.raises(DomainError) as reused:
        opened.submit(checkpoint(pid, base=1))
    assert reused.value.code == "idempotency_conflict"

    # New work continues on migrated rows, and part numbers used before migration stay used.
    last = expected[-1].revision
    if version == 2:
        with pytest.raises(DomainError, match="next is 2"):
            opened.submit(edit(pid, last, "define_part", definition))
        definition = {**definition, "revision": 2}
    result = opened.submit(edit(pid, last, "define_part", definition))
    assert ProjectService(root).get_project(pid) == result.snapshot
    assert len(result.snapshot.checkpoints) == 2

    backup = root / f"projects.v{version}.backup.sqlite"
    restored = tmp_path / "restored"
    restored.mkdir()
    (restored / "projects.sqlite").write_bytes(backup.read_bytes())
    assert store_version(restored)[0] == version
    assert ProjectService(restored).get_project(pid) == expected[-1]


def assert_untouched(root, pid):
    """The old store still has its layout, and the next normal open migrates it."""
    found, tables = store_version(root)
    assert found == 1 and "revisions" in tables and "revision_data" not in tables
    assert not list(root.glob(".backup-*"))
    assert ProjectService(root).get_project(pid).revision == 1
    assert store_version(root)[0] == 3


@pytest.fixture
def old_root(service, tmp_path):
    pid = project(service).project_id
    service.submit(checkpoint(pid))
    root = tmp_path / "old"
    old_store(service, root, 1)
    return root, pid


@pytest.mark.parametrize("target", ["ves.service.write_revision", "ves.service.os.replace"])
def test_crash_during_migration_or_backup(old_root, target):
    """The process ends without cleanup, as in a power cut."""
    root, pid = old_root
    script = (
        "import os, sys, pathlib, unittest.mock as mock; from ves.service import ProjectService; "
        "mock.patch(sys.argv[2], lambda *a: os._exit(9)).start(); "
        "ProjectService(pathlib.Path(sys.argv[1]))"
    )
    done = subprocess.run([sys.executable, "-c", script, str(root), target], timeout=30)
    assert done.returncode == 9
    for leftover in root.glob(".backup-*"):
        leftover.unlink()
    assert_untouched(root, pid)


def test_full_disk_during_migration(old_root, monkeypatch):
    root, pid = old_root
    connect = sqlite3.connect

    def full(path, **options):
        db = connect(path, **options)
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        db.execute(f"PRAGMA max_page_count={max(pages, 1)}")
        return db

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", full)
        with pytest.raises(DomainError, match="full") as error:
            ProjectService(root)
        assert error.value.code == "store_error"
    assert_untouched(root, pid)


def test_full_disk_during_backup(old_root, monkeypatch):
    root, pid = old_root
    connect = sqlite3.connect

    class Full(sqlite3.Connection):
        def backup(self, target, **options):
            target.execute("PRAGMA max_page_count=1")
            target.execute("CREATE TABLE filler (x)")

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Full, **k))
        with pytest.raises(DomainError, match="full"):
            ProjectService(root)
    assert not list(root.glob("*.backup.sqlite"))
    assert_untouched(root, pid)


@pytest.mark.skipif(sys.platform == "win32", reason="Uses a POSIX file size limit")
def test_file_size_limit_during_backup_leaves_nothing(old_root):
    root, pid = old_root
    db = sqlite3.connect(root / "projects.sqlite")
    # Large enough that SQLite has to spill its cache, which leaves a journal behind.
    db.execute("CREATE TABLE filler (x)")
    db.executemany("INSERT INTO filler VALUES (randomblob(1000))", [()] * 4000)
    db.commit()
    db.close()
    script = (
        "import resource, sys, pathlib; from ves.service import DomainError, ProjectService\n"
        "resource.setrlimit(resource.RLIMIT_FSIZE, (200000, 200000))\n"
        "try: ProjectService(pathlib.Path(sys.argv[1]))\n"
        "except DomainError as error: sys.exit(5 if error.code == 'store_error' else 6)"
    )
    done = subprocess.run([sys.executable, "-c", script, str(root)], timeout=30)
    assert done.returncode == 5
    assert_untouched(root, pid)


DAMAGE = {
    "truncated": "UPDATE revisions SET snapshot=substr(snapshot,1,40)",
    "not-utf8": "UPDATE revisions SET snapshot=CAST(x'7bff7d' AS TEXT)",
    "not-a-snapshot": "UPDATE revisions SET snapshot='{}'",
    "another-revision": "UPDATE revisions SET snapshot=json_set(snapshot,'$.revision',9)",
    "missing": "DELETE FROM revisions",
}


@pytest.mark.parametrize("revision", [1, 2])
@pytest.mark.parametrize("damage", DAMAGE)
def test_damaged_old_revision_stops_the_upgrade_safely(service, tmp_path, damage, revision):
    pid = project(service).project_id
    for base in range(2):
        service.submit(checkpoint(pid, base, f"k{base}"))
    root = tmp_path / "old"
    old_store(service, root, 1)
    db = sqlite3.connect(root / "projects.sqlite")
    db.execute(f"{DAMAGE[damage]} WHERE revision=?", (revision,))
    db.commit()
    before = list(db.iterdump()) if damage != "not-utf8" else None
    db.close()

    with pytest.raises(DomainError, match=f"{pid} revision {revision} ") as error:
        ProjectService(root)
    assert (error.value.code, error.value.status) == ("revision_corrupt", 409)
    found, tables = store_version(root)
    assert found == 1 and "revisions" in tables and "revision_data" not in tables
    if before:
        db = sqlite3.connect(root / "projects.sqlite")
        assert list(db.iterdump()) == before
        db.close()


def test_invalid_latest_snapshot_stops_the_upgrade_safely(old_root):
    """Readable JSON for the right revision, but not a valid project."""
    root, pid = old_root
    db = sqlite3.connect(root / "projects.sqlite")
    db.execute("UPDATE revisions SET snapshot=json_set(snapshot,'$.name',7) WHERE revision=1")
    db.commit()
    db.close()
    with pytest.raises(DomainError, match=f"{pid} revision 1 is not a valid snapshot"):
        ProjectService(root)
    assert store_version(root)[0] == 1


@pytest.mark.parametrize("result", ["{", "[]", "5", "null", "{}"])
def test_damaged_old_receipt_stops_the_upgrade_safely(old_root, result):
    root, pid = old_root
    db = sqlite3.connect(root / "projects.sqlite")
    db.execute("UPDATE receipts SET result=?", (result,))
    db.commit()
    db.close()
    with pytest.raises(DomainError, match=f"{pid} receipt 'checkpoint' is damaged"):
        ProjectService(root)
    assert store_version(root)[0] == 1


def test_documented_restore_after_a_killed_process(old_root):
    """The steps in ADR-007. The killed process leaves a -wal file that must not be reused."""
    root, pid = old_root
    script = (
        "import os, sys, pathlib; from uuid import UUID; from ves.contracts import Command\n"
        "from ves.service import ProjectService\n"
        "service = ProjectService(pathlib.Path(sys.argv[1]))\n"
        "with service._connect() as reader:\n"
        "    reader.execute('BEGIN'); reader.execute('SELECT * FROM projects').fetchall()\n"
        "    service.submit(Command(project_id=UUID(sys.argv[2]), base_revision=1,\n"
        "        idempotency_key='late', operation='create_checkpoint', args={'label': 'Late'}))\n"
        "    os._exit(9)"
    )
    done = subprocess.run([sys.executable, "-c", script, str(root), str(pid)], timeout=30)
    assert done.returncode == 9
    assert (root / "projects.sqlite-wal").stat().st_size > 0
    aside = root / "aside"
    aside.mkdir()
    for name in ("projects.sqlite", "projects.sqlite-wal", "projects.sqlite-shm"):
        if (root / name).exists():
            (root / name).rename(aside / name)
    shutil.copy(root / "projects.v1.backup.sqlite", root / "projects.sqlite")

    db = sqlite3.connect(root / "projects.sqlite")
    assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    db.close()
    assert_untouched(root, pid)
    # The replaced store was moved, not lost.
    assert ProjectService(aside).get_project(pid).revision == 2


def open_together(root, count):
    """Real processes, released at the same moment."""
    script = (
        "import sys, pathlib; from ves.service import ProjectService; "
        "print('ready', flush=True); sys.stdin.readline(); "
        "ProjectService(pathlib.Path(sys.argv[1]))"
    )
    options = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    openers = [
        subprocess.Popen([sys.executable, "-c", script, str(root)], text=True, **options)
        for _ in range(count)
    ]
    for opener in openers:
        opener.stdout.readline()
    for opener in openers:
        opener.stdin.write("go\n")
        opener.stdin.flush()
    errors = [opener.communicate(timeout=60)[1] for opener in openers]
    assert [o.returncode for o in openers] == [0] * count, errors


def test_processes_can_open_a_new_store_together(tmp_path):
    for attempt in range(3):
        open_together(tmp_path / str(attempt), 6)


def test_old_store_opened_together_migrates_once(old_root, monkeypatch):
    root, pid = old_root
    backups = []
    backup = ProjectService._backup

    def counted(self, version):
        backups.append(version)
        time.sleep(0.2)
        backup(self, version)

    monkeypatch.setattr(ProjectService, "_backup", counted)
    with ThreadPoolExecutor(max_workers=4) as pool:
        opened = list(pool.map(lambda _: ProjectService(root), range(4)))
    assert backups == [1]
    assert [s.get_project(pid).revision for s in opened] == [1] * 4


def test_old_store_opened_by_several_processes(old_root):
    root, pid = old_root
    open_together(root, 4)
    # A second migration would have replaced the version 1 backup with a version 3 copy.
    db = sqlite3.connect(root / "projects.v1.backup.sqlite")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    db.close()
    assert ProjectService(root).get_project(pid).revision == 1


def test_failed_and_dry_edits_change_nothing(service):
    pid = project(service).project_id

    def rows():
        with service._connect() as db:
            tables = ("projects", "revision_data", "receipts", "identities")
            return [db.execute(f"SELECT * FROM {t}").fetchall() for t in tables]

    before = rows()
    command = edit(pid, 0, "define_part", part())
    service.submit(command.model_copy(update={"dry_run": True}))
    with pytest.raises(DomainError):
        service.submit(edit(pid, 0, "define_part", part(revision=2)))
    with pytest.raises(DomainError):
        service.submit(edit(pid, 0, "remove_joint", {"joint_id": str(uuid4())}))
    assert rows() == before


def test_receipt_that_disagrees_with_its_revision_is_kept(service, tmp_path):
    pid = project(service).project_id
    command = checkpoint(pid)
    service.submit(command)
    root = tmp_path / "old"
    old_store(service, root, 1)
    db = sqlite3.connect(root / "projects.sqlite")
    result = json.loads(db.execute("SELECT result FROM receipts").fetchone()[0])
    result["snapshot"]["name"] = "What the caller really saw"
    db.execute("UPDATE receipts SET result=?", (json.dumps(result),))
    db.commit()
    db.close()
    assert ProjectService(root).submit(command).snapshot.name == "What the caller really saw"


def test_each_command_stores_one_compressed_snapshot(service):
    """Version 2 stored the full text twice. ADR-007 has the 300-part measurement."""
    pid = project(service).project_id
    for base in range(40):
        service.submit(edit(pid, base, "define_part", part(f"part-{base}")))
    with service._connect() as db:
        stored = db.execute("SELECT sum(length(data)) FROM revision_data").fetchone()[0]
        text = sum(len(read_revision(db, str(pid), r)) for r in range(41))
        receipts = db.execute("SELECT max(length(result)) FROM receipts").fetchone()[0]
    assert receipts < 500 and stored < text / 4


@pytest.mark.parametrize("damage", ["data=x'00'", "data=substr(data,1,20)", "sha256='0'"])
def test_damaged_revision_gives_a_clear_error(service, damage):
    pid = project(service).project_id
    service.submit(checkpoint(pid))
    with service._connect() as db:
        db.execute(f"UPDATE revision_data SET {damage} WHERE revision=1")
    for attempt in (
        lambda: service.get_project(pid),
        lambda: service.submit(checkpoint(pid)),
        lambda: service.submit(checkpoint(pid, base=1, key="next")),
    ):
        with pytest.raises(DomainError) as error:
            attempt()
        assert error.value.code == "revision_corrupt"
    assert service.get_project(pid, 0).revision == 0


def test_valid_blob_from_another_revision_is_detected(service):
    pid = project(service).project_id
    service.submit(checkpoint(pid))
    with service._connect() as db:
        db.execute(
            "UPDATE revision_data SET data=(SELECT data FROM revision_data WHERE revision=0)"
        )
    with pytest.raises(DomainError, match="failed its digest"):
        service.get_project(pid)


def test_known_overhang_must_leave_length(service):
    pid = project(service).project_id
    args = json.loads(
        spec(length_mm=4000, wheelbase_mm=2600, front_overhang_mm=3000).model_dump_json()
    )
    with pytest.raises(DomainError, match="leave no length"):
        service.submit(edit(pid, 0, "set_vehicle_spec", args))
    service.submit(edit(pid, 0, "set_vehicle_spec", {**args, "front_overhang_mm": 900}))


def test_storage_errors_are_structured(service, tmp_path, monkeypatch):
    pid = project(service).project_id
    with pytest.raises(DomainError) as error:
        service.get_project(pid, 10**20)
    assert (error.value.code, error.value.status) == ("out_of_range", 422)
    monkeypatch.setattr("ves.service.LOCK_TIMEOUT_S", 0.1)
    with service._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        with pytest.raises(DomainError) as error:
            service.submit(checkpoint(pid))
    assert (error.value.code, error.value.status) == ("store_busy", 503)
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "projects.sqlite").write_bytes(b"not a database" * 100)
    with pytest.raises(DomainError) as error:
        ProjectService(broken)
    assert (error.value.code, error.value.status) == ("store_error", 503)


def test_current_store_opens_and_reads_while_another_writer_is_active(service, monkeypatch):
    pid = project(service).project_id
    service.submit(checkpoint(pid))
    monkeypatch.setattr("ves.service.LOCK_TIMEOUT_S", 0.1)
    with service._connect() as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE projects SET revision=revision")
        opened = ProjectService(service.root)
        assert opened.get_project(pid).revision == 1
        assert opened.inspect(pid) == service.inspect(pid)
        assert opened.graph_status(pid).revision == 1
        assert JobService(opened).list(pid) == []
        with pytest.raises(DomainError) as error:
            opened.submit(checkpoint(pid, 1, "second"))
        assert error.value.code == "store_busy"


def test_rollback_is_a_new_revision_and_keeps_history(service):
    pid = project(service).project_id
    first = part()
    service.submit(edit(pid, 0, "define_part", first))
    service.submit(edit(pid, 1, "create_checkpoint", {"label": "Good"}))
    bad = service.submit(edit(pid, 2, "define_part", {**first, "revision": 2, "slug": "bad"}))
    command = edit(pid, 3, "rollback", {"revision": 1})
    result = service.submit(command)
    assert result.new_revision == 4
    assert result.snapshot.assembly == service.get_project(pid, 1).assembly
    assert [c.label for c in result.snapshot.checkpoints] == ["Good"]
    assert service.get_project(pid, 3) == bad.snapshot
    assert service.submit(command).replayed and service.get_project(pid).revision == 4
    # Revision 2 of this part already means something in revision 3 of the project.
    with pytest.raises(DomainError, match="next is 3"):
        service.submit(edit(pid, 4, "define_part", {**first, "revision": 2}))
    # Undo the rollback.
    redo = service.submit(edit(pid, 4, "rollback", {"revision": 3}))
    assert redo.snapshot.assembly == bad.snapshot.assembly


def test_rollback_limits(service):
    pid = project(service).project_id
    original = json.loads(spec().model_dump_json())
    service.submit(edit(pid, 0, "set_vehicle_spec", original))
    for target in (1, 2):
        with pytest.raises(DomainError) as error:
            service.submit(edit(pid, 1, "rollback", {"revision": target}))
        assert error.value.code == "rollback_target"
    with pytest.raises(DomainError) as stale:
        service.submit(edit(pid, 0, "rollback", {"revision": 0}, key="stale"))
    assert stale.value.code == "stale_revision"
    empty = service.submit(edit(pid, 1, "rollback", {"revision": 0})).snapshot
    assert empty.vehicle_spec is None and empty.schema_version == "1.0"
    replacement = json.loads(spec().model_dump_json())
    with pytest.raises(DomainError, match="cannot be replaced"):
        service.submit(edit(pid, 2, "set_vehicle_spec", replacement))
    assert service.submit(edit(pid, 2, "set_vehicle_spec", original)).new_revision == 3


def test_part_artifacts_must_exist_when_defined(service):
    pid = project(service).project_id
    absent = "sha256:" + "0" * 64
    source = [{"role": "step", "artifact_id": absent}]
    for dry_run in (True, False):
        command = edit(pid, 0, "define_part", part(artifacts=source))
        with pytest.raises(DomainError) as error:
            service.submit(command.model_copy(update={"dry_run": dry_run}))
        assert (error.value.code, error.value.status) == ("artifact_missing", 422)
    stored = service.artifacts.put(b"step bytes")
    source = [{"role": "step", "artifact_id": stored.artifact_id}]
    definition = part(artifacts=source)
    command = edit(pid, 0, "define_part", definition)
    service.submit(command)
    assert service.inspect(pid) == []

    # Existing data stays readable, replayable and restorable. inspect reports the gap.
    (service.artifacts.root / stored.sha256).unlink()
    (finding,) = service.inspect(pid)
    assert (finding.rule, finding.severity) == ("artifact-missing", "error")
    assert str(finding.subject_ids[0]) == definition["part_id"]
    assert finding.part_revision == 1
    assert service.submit(command).replayed
    service.submit(edit(pid, 1, "create_checkpoint", {"label": "Still editable"}))
    service.submit(edit(pid, 2, "rollback", {"revision": 1}))
    with pytest.raises(DomainError) as error:
        service.submit(edit(pid, 3, "define_part", {**definition, "revision": 2}))
    assert error.value.code == "artifact_missing"


def test_a_missing_file_names_the_only_part_revision_that_needs_it(service):
    pid = project(service).project_id
    stored = [service.artifacts.put(data) for data in (b"one", b"two")]
    first = part(artifacts=[{"role": "step", "artifact_id": stored[0].artifact_id}])
    second = {**first, "revision": 2}
    second["artifacts"] = [{"role": "step", "artifact_id": stored[1].artifact_id}]
    for base, definition in enumerate((first, second)):
        service.submit(edit(pid, base, "define_part", definition))
    (service.artifacts.root / stored[1].sha256).unlink()
    (finding,) = service.inspect(pid)
    assert ([str(i) for i in finding.subject_ids], finding.part_revision) == ([first["part_id"]], 2)


@pytest.mark.parametrize(
    "change,expected",
    [
        ({"slug": "Bad Slug"}, "recipe.slug: String should match pattern"),
        ({"steps": [{"op": "extrude", "id": "a"}]}, "recipe.steps.0.extrude.profile: Field req"),
        ({"steps": [{"op": "secret-value"}]}, "recipe.steps.0: 'op' must be 'extrude'"),
        ({"parameters": {"secret-value\n": 1}}, "recipe.parameters.?.[key]: String should match"),
        ({"distance": "secret-value"}, "recipe.distance: Extra inputs are not permitted"),
    ],
)
def test_a_refused_recipe_names_the_field_and_not_its_value(change, expected):
    recipe = {**json.loads(fixture_text("box")), **change}
    with pytest.raises(ValidationError) as error:
        JOB_TYPES["cad-recipe"].params.model_validate({"recipe": recipe})
    message = validation_reasons(error.value)
    assert expected in message
    assert "secret-value" not in message and "Bad Slug" not in message


def test_an_opened_artifact_is_checked_and_read_in_blocks(service):
    store = service.artifacts
    block = CheckedFile.BLOCK
    for size in (0, 1, block - 1, block, block + 1, 3 * block + 7, store.LIMIT):
        data = os.urandom(size)
        file = store.open(store.put(data).artifact_id)
        parts = list(file)
        assert b"".join(parts) == data and file.size_bytes == size
        assert all(0 < len(p) <= block for p in parts)
        file.close()


def test_an_opened_artifact_does_not_fill_the_memory(service):
    artifact = service.artifacts.put(
        os.urandom(service.artifacts.MAX), service.artifacts.MAX
    ).artifact_id
    tracemalloc.start()
    try:
        file = service.artifacts.open(artifact)
        assert sum(len(part) for part in file) == service.artifacts.MAX
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    file.close()
    assert peak < 1024 * 1024


@pytest.mark.parametrize("change", ["overwrite", "shorten"])
def test_a_block_that_changed_after_the_check_is_never_handed_out(service, change):
    block = CheckedFile.BLOCK
    data = os.urandom(4 * block)
    artifact = service.artifacts.put(data)
    file = service.artifacts.open(artifact.artifact_id)
    blocks = iter(file)
    received = [next(blocks)]
    with (service.artifacts.root / artifact.sha256).open("r+b") as stream:
        if change == "shorten":
            stream.truncate(2 * block + 5)
        else:
            stream.seek(2 * block + 5)
            stream.write(bytes([data[2 * block + 5] ^ 1]))
    with pytest.raises(DomainError) as error:
        for part in blocks:
            received.append(part)
    assert error.value.code == "artifact_corrupt"
    assert b"".join(received) == data[: 2 * block]
    file.close()


def test_a_new_file_over_its_limit_is_refused(service):
    store = service.artifacts
    for size, limit in (
        (store.LIMIT + 1, {}),
        (4, {"limit": 3}),
        (store.MAX + 1, {"limit": 2**40}),
    ):
        with pytest.raises(DomainError) as error:
            store.put(bytes(size), **limit)
        assert error.value.code == "artifact_limit"
    assert not list(store.root.iterdir())


def test_a_refused_artifact_is_not_left_open(service):
    artifact = service.artifacts.put(b"data")
    path = service.artifacts.root / artifact.sha256
    for content, code in (
        (b"Data", "artifact_corrupt"),
        (b"x" * (service.artifacts.MAX + 1), "artifact_limit"),
    ):
        path.write_bytes(content)
        for read in (service.artifacts.open, service.artifacts.get):
            with pytest.raises(DomainError) as error:
                read(artifact.artifact_id)
            assert error.value.code == code
        # Python warns about an open file, and Windows refuses to delete one.
        path.unlink()
    with pytest.raises(DomainError) as error:
        service.artifacts.open(artifact.artifact_id)
    assert error.value.code == "not_found"


def test_projects_are_listed_in_pages(service):
    made = {project(service).project_id}
    for i in range(4):
        made.add(
            service.create_project(CreateProject(name=f"P{i}", creation_key=f"p{i}")).project_id
        )
    pid = max(made)
    service.submit(checkpoint(pid))
    everything = service.list_projects()
    assert {p.project_id for p in everything} == made
    current = service.get_project(pid)
    assert (everything[-1].name, everything[-1].revision) == (current.name, 1)
    pages, after = [], None
    while page := service.list_projects(2, after):
        assert len(page) <= 2
        pages += page
        after = page[-1].project_id
    assert pages == everything
    assert len(service.list_projects(0)) == 1  # Never unlimited.


def test_revisions_are_listed_in_pages(service):
    pid = project(service).project_id
    service.submit(checkpoint(pid))
    service.submit(edit(pid, 1, "define_part", part()))
    service.submit(edit(pid, 2, "rollback", {"revision": 0}))
    listed = service.list_revisions(pid)
    assert [(r.revision, r.operation) for r in listed] == [
        (3, "rollback"),
        (2, "define_part"),
        (1, "create_checkpoint"),
        (0, "create_project"),
    ]
    label = checkpoint(pid).args.label
    assert [r.name for r in listed] == [None, part()["slug"], label, None]
    with service._connect() as db:  # A damaged receipt hides its own name and no other.
        db.execute("UPDATE receipts SET request='{' WHERE json_extract(result,'$.new_revision')=2")
    names = [r.name for r in service.list_revisions(pid)]
    assert names == [None, None, label, None]
    listed = service.list_revisions(pid)
    times = [datetime.fromisoformat(r.created_at) for r in listed]
    assert times == sorted(times, reverse=True) and times[0].utcoffset() == timedelta(0)
    assert service.list_revisions(pid, 2) == listed[:2]
    assert service.list_revisions(pid, 2, before=2) == listed[2:]
    assert service.list_revisions(pid, before=0) == []
    with pytest.raises(DomainError, match="Project does not exist"):
        service.list_revisions(uuid4())


@pytest.mark.parametrize("version", [1, 3])
def test_older_revisions_keep_their_operation_without_a_time(service, tmp_path, version):
    """Version 3 stores from before the revision log are filled in once, without a backup."""
    pid = project(service).project_id
    service.submit(checkpoint(pid))
    service.submit(checkpoint(pid, base=1, key="second"))
    root = service.root
    if version == 1:
        root = tmp_path / "old"
        old_store(service, root, 1)
    else:
        with service._connect() as db:
            db.execute("DROP TABLE revision_log")
            db.execute("UPDATE receipts SET request='{' WHERE key='second'")
    opened = ProjectService(root)
    second = "create_checkpoint" if version == 1 else None
    expected = [(2, second, None), (1, "create_checkpoint", None), (0, "create_project", None)]
    found = opened.list_revisions(pid)
    assert [(r.revision, r.operation, r.created_at) for r in found] == expected
    assert len(list(root.glob("*.backup.sqlite"))) == (1 if version == 1 else 0)
    opened.submit(checkpoint(pid, base=2, key="third"))
    newest = ProjectService(root).list_revisions(pid, 1)[0]
    assert newest.operation == "create_checkpoint" and newest.created_at


def test_filling_the_revision_log_takes_work_in_proportion(service):
    """Counts SQLite instructions, which do not depend on the speed of the machine."""

    def work(count):
        pid = str(
            service.create_project(CreateProject(name="Big", creation_key=str(count))).project_id
        )
        steps = [0]

        def tick():
            steps[0] += 1

        with service._connect() as db:
            revisions = range(1, count + 1)
            db.executemany(
                "INSERT INTO revision_data VALUES (?,?,x'00','')", [(pid, r) for r in revisions]
            )
            request = json.dumps({"operation": "define_part"})
            db.executemany(
                "INSERT INTO receipts VALUES (?,?,?,?)",
                [
                    (pid, str(r), request, json.dumps({"new_revision": r}))
                    for r in revisions
                    if r % 9
                ],
            )
            db.execute("UPDATE projects SET revision=? WHERE id=?", (count, pid))
            db.execute("DROP TABLE revision_log")
            db.commit()
            db.set_progress_handler(tick, 1000)
            service._migrate(db)
            db.set_progress_handler(None, 0)
            found = dict(
                db.execute("SELECT revision,operation FROM revision_log WHERE project_id=?", (pid,))
            )
            db.execute("DELETE FROM revision_data")
            db.execute("DELETE FROM receipts")
        assert found == {0: "create_project"} | {
            r: "define_part" if r % 9 else None for r in revisions
        }
        return steps[0]

    small, large = work(500), work(4000)
    assert large < small * 16, (small, large)  # Eight times the rows. A square would be 64.


@pytest.mark.parametrize(
    "damaged", ["'{'", "'[]'", """'{"name":7,"creation_key":"d"}'""", "CAST(x'7bff7d' AS TEXT)"]
)
def test_project_with_a_damaged_name_is_still_listed(service, damaged):
    healthy = project(service).project_id
    broken = service.create_project(CreateProject(name="Broken", creation_key="d")).project_id
    with service._connect() as db:
        db.execute(f"UPDATE projects SET create_request={damaged} WHERE id=?", (str(broken),))
    names = {p.project_id: p.name for p in service.list_projects()}
    assert names == {healthy: service.get_project(healthy).name, broken: None}
    assert service.get_project(broken).name == "Broken"
