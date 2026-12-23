import hashlib
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ves.contracts import Command, CreateProject, VehicleSpec
from ves.service import ArtifactStore, DomainError, ProjectService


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
        {
            "length_mm": 4600,
            "wheelbase_mm": 2700,
            "front_overhang_mm": 900,
            "rear_overhang_mm": 900,
        },
        {"width_mm": 1800, "track_mm": 1900},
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
