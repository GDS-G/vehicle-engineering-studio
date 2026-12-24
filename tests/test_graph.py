"""Synthetic generation graph. Values are test inputs, not a vehicle design."""

import typing
from dataclasses import replace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ves.contracts import Command, CreateProject, JobRequest, VehicleSpec
from ves.graph import (
    SPEC_FIELDS_1_4,
    SPEC_FIELDS_1_5,
    GenerationGraph,
    GraphNode,
    SpecField,
    topological_order,
)
from ves.jobs import JOB_TYPES, JobRunner, JobService
from ves.service import DomainError, ProjectService

DIMENSIONS = typing.get_args(SpecField)


def node(node_id, *inputs, **changes):
    return {
        "node_id": node_id,
        "kind": "fixture",
        "generator": "mock",
        "generator_version": "1",
        "inputs": list(inputs),
        **changes,
    }


class Studio:
    def __init__(self, root):
        self.service = ProjectService(root)
        self.jobs, self.runner = JobService(self.service), JobRunner(self.service, poll_s=0.02)
        self.id = self.service.create_project(
            CreateProject(name="Graph", creation_key="g")
        ).project_id
        self.revision = 0

    def do(self, operation, args, version="1.2"):
        result = self.service.submit(
            Command.model_validate(
                {
                    "schema_version": version,
                    "project_id": self.id,
                    "base_revision": self.revision,
                    "idempotency_key": str(uuid4()),
                    "operation": operation,
                    "args": args,
                }
            )
        )
        self.revision = result.new_revision
        return result.snapshot

    def dirty(self):
        return self.service.graph_status(self.id).dirty

    def mark_built(self):
        """Record a finished build for every node without running a worker."""
        with self.service._connect() as db:
            for digest in self.service._fingerprints(self.service._snapshot(db, self.id)).values():
                db.execute(
                    "INSERT OR IGNORE INTO builds VALUES (?,?,?)", (str(self.id), digest, "test")
                )

    def node_job(self, node_id):
        return {
            "project_id": self.id,
            "base_revision": self.revision,
            "idempotency_key": str(uuid4()),
            "node_id": node_id,
        }


@pytest.fixture
def studio(tmp_path):
    return Studio(tmp_path / "projects")


def spec(vehicle_id, **values):
    return {
        "vehicle_id": vehicle_id,
        "name": "Synthetic",
        "unknown_reasons": {n: "Not supplied" for n in DIMENSIONS if n not in values},
        "provenance": "Synthetic test",
        **values,
    }


@pytest.fixture
def vehicle(studio):
    """P17 section 9 example: chassis and body read the wheelbase, the rim does not."""
    paint = {"material_id": str(uuid4()), "slug": "paint", "base_color_rgba": (1, 0, 0, 1)}
    identity = str(uuid4())
    studio.do("set_vehicle_spec", spec(identity, wheelbase_mm=2700, rim_diameter_in=18))
    studio.do("define_material", paint)
    for item in (
        node("chassis", spec_fields=["wheelbase_mm"]),
        node("body", "chassis"),
        node("rim", spec_fields=["rim_diameter_in"]),
        node("paint", material_ids=[paint["material_id"]]),
        node("export", "body", "rim", "paint"),
    ):
        studio.do("define_node", item)
    studio.mark_built()
    assert studio.dirty() == []
    return {"paint": paint, "id": identity}


def test_wheelbase_change_dirties_body_not_rim(studio, vehicle):
    studio.do("set_vehicle_spec", spec(vehicle["id"], wheelbase_mm=2800, rim_diameter_in=18))
    assert studio.dirty() == ["chassis", "body", "export"]


def test_paint_change_dirties_material_and_export_only(studio, vehicle):
    studio.do("define_material", {**vehicle["paint"], "base_color_rgba": (0, 0, 1, 1)})
    assert studio.dirty() == ["paint", "export"]
    studio.mark_built()
    studio.do("define_material", {**vehicle["paint"], "base_color_rgba": (0, 0, 1, 1), "slug": "b"})
    assert studio.dirty() == []  # A slug is only an alias.


def test_generator_version_and_unrelated_edits(studio, vehicle):
    studio.do("create_checkpoint", {"label": "Nothing to rebuild"})
    assert studio.dirty() == []
    studio.do("define_node", node("rim", spec_fields=["rim_diameter_in"], generator_version="2"))
    assert studio.dirty() == ["rim", "export"]


def test_rollback_reuses_earlier_builds(studio, vehicle):
    before = studio.revision
    studio.do("set_vehicle_spec", spec(vehicle["id"], wheelbase_mm=2800, rim_diameter_in=18))
    assert studio.dirty()
    studio.do("rollback", {"revision": before})
    assert studio.dirty() == []


def test_parameter_types_are_distinct(studio):
    studio.do("define_node", node("a", parameters={"count": 1}))
    studio.mark_built()
    for value in (1.0, True, "1"):
        studio.do("define_node", node("a", parameters={"count": value}))
        assert studio.dirty() == ["a"]
        stored = studio.service.get_project(studio.id).graph.nodes[0].parameters["count"]
        assert type(stored) is type(value)


def test_order_is_reproducible():
    items = [node("z"), node("a", "m"), node("m", "z"), node("b")]
    for order in (items, items[::-1]):
        graph = GenerationGraph(nodes=[GraphNode.model_validate(n) for n in order])
        assert topological_order(graph) == ["b", "z", "m", "a"]


def test_invalid_graph_edits_leave_revision_unchanged(studio, vehicle):
    before = studio.revision
    for operation, args, reason in (
        ("define_node", node("chassis", "export"), "cycle"),
        ("define_node", node("loop", "loop"), "cycle"),
        ("define_node", node("door", "missing"), "unknown inputs"),
        ("define_node", node("trim", material_ids=[str(uuid4())]), "unknown material"),
        ("remove_node", {"node_id": "body"}, "unknown inputs"),
        ("remove_node", {"node_id": "nothing"}, "does not exist"),
    ):
        with pytest.raises(DomainError, match=reason):
            studio.do(operation, args)
    assert studio.service.get_project(studio.id).revision == before
    studio.do("remove_node", {"node_id": "export"})
    assert "export" not in studio.service.graph_status(studio.id).order
    with pytest.raises(ValidationError, match="needs schema_version 1.2"):
        studio.do("define_node", node("late"), version="1.1")


def test_spec_fields_match_vehicle_dimensions():
    assert set(DIMENSIONS) == {
        n for n in VehicleSpec.model_fields if n.endswith("_mm") or n.endswith("_in")
    } | {"construction", "body_type"}


def test_nodes_that_read_the_new_details_need_schema_1_4(studio):
    identity = str(uuid4())
    old = spec(identity, wheelbase_mm=2700)
    assert studio.do("define_node", node("rim", spec_fields=["track_mm"])).schema_version == "1.2"
    for name in sorted(SPEC_FIELDS_1_4):
        with pytest.raises(ValidationError, match="need schema_version 1.4"):
            studio.do("define_node", node("axle", spec_fields=[name]), version="1.3")
    axle = node("axle", spec_fields=["front_track_mm"])
    assert studio.do("define_node", axle, version="1.4").schema_version == "1.4"

    studio.do("set_vehicle_spec", {**old, "front_track_mm": 1500}, version="1.4")
    studio.mark_built()
    assert studio.dirty() == []
    studio.do("set_vehicle_spec", {**old, "front_track_mm": 1510}, version="1.4")
    assert studio.dirty() == ["axle"]
    studio.do("set_vehicle_spec", old)
    assert studio.do("remove_node", {"node_id": "axle"}).schema_version == "1.2"


def test_nodes_that_read_the_tyre_sizes_need_schema_1_5(studio):
    old = spec(str(uuid4()), wheelbase_mm=2700)
    for name in sorted(SPEC_FIELDS_1_5):
        with pytest.raises(ValidationError, match="need schema_version 1.5"):
            studio.do("define_node", node("wheel", spec_fields=[name]), version="1.4")
    wheel = node("wheel", spec_fields=list(DIMENSIONS))  # Every field fits in one node.
    assert studio.do("define_node", wheel, version="1.5").schema_version == "1.5"
    studio.do("set_vehicle_spec", {**old, "tyre_diameter_mm": 640}, version="1.5")
    studio.mark_built()
    assert studio.dirty() == []
    studio.do("set_vehicle_spec", {**old, "tyre_diameter_mm": 650}, version="1.5")
    assert studio.dirty() == ["wheel"]
    studio.do("set_vehicle_spec", old)
    assert studio.do("remove_node", {"node_id": "wheel"}).schema_version == "1.2"


def test_node_jobs_build_in_order_with_frozen_inputs(studio):
    identity = str(uuid4())
    studio.do("set_vehicle_spec", spec(identity, wheelbase_mm=2700))
    studio.do(
        "define_node", node("body", spec_fields=["wheelbase_mm"], parameters={"text": "body"})
    )
    studio.do("define_node", node("export", "body"))

    def submit(node_id):
        return studio.jobs.submit(JobRequest.model_validate(studio.node_job(node_id)))

    with pytest.raises(DomainError) as early:
        submit("export")
    assert early.value.code == "inputs_dirty"
    body = submit("body")
    # The spec changes while the job waits. The result still counts for its own inputs only.
    built_at = studio.revision
    studio.do("set_vehicle_spec", spec(identity, wheelbase_mm=2800))
    studio.runner.run_until_idle()
    done = studio.jobs.get(body.job_id)
    assert done.status == "succeeded" and done.report["spec"] == {"wheelbase_mm": 2700}
    assert studio.dirty() == ["body", "export"]
    assert studio.service.graph_status(studio.id, built_at).dirty == ["export"]
    assert studio.service.get_project(studio.id).revision == studio.revision
    studio.do("rollback", {"revision": built_at})
    export = submit("export")
    studio.runner.run_until_idle()
    upstream = studio.jobs.get(export.job_id).report["upstream"]
    assert upstream["body"][0]["artifact_id"] == done.artifacts[0].artifact_id
    assert studio.dirty() == []


def test_failed_node_job_stays_dirty_and_version_must_match(studio):
    studio.do("define_node", node("bad", parameters={"fail": True}))
    studio.do("define_node", node("old", generator_version="0"))
    studio.do("define_node", node("odd", generator="manual"))
    job = studio.jobs.submit(JobRequest.model_validate(studio.node_job("bad")))
    studio.runner.run_until_idle()
    assert studio.jobs.get(job.job_id).status == "failed"
    assert "bad" in studio.dirty()
    for node_id, code in (("old", "generator_version"), ("odd", "unsupported_job")):
        with pytest.raises(DomainError) as error:
            studio.jobs.submit(JobRequest.model_validate(studio.node_job(node_id)))
        assert error.value.code == code


def test_queued_node_job_cannot_build_with_a_newer_generator(studio, monkeypatch):
    studio.do("define_node", node("body"))
    job = studio.jobs.submit(JobRequest.model_validate(studio.node_job("body")))
    monkeypatch.setitem(JOB_TYPES, "mock", replace(JOB_TYPES["mock"], version="2"))
    studio.runner.run_until_idle()
    done = studio.jobs.get(job.job_id)
    assert (done.status, done.error.code) == ("failed", "generator_version")
    assert studio.dirty() == ["body"]


def test_missing_output_makes_a_node_dirty_again(studio):
    studio.do("define_node", node("body", parameters={"text": "body"}))
    studio.do("define_node", node("export", "body", parameters={"text": "export"}))

    def build(node_id):
        job = studio.jobs.submit(JobRequest.model_validate(studio.node_job(node_id)))
        studio.runner.run_until_idle()
        return studio.jobs.get(job.job_id)

    (body,) = build("body").artifacts
    build("export")
    status = studio.service.graph_status(studio.id)
    assert (status.dirty, status.missing_outputs) == ([], [])
    (studio.service.artifacts.root / body.artifact_id.removeprefix("sha256:")).unlink()
    status = studio.service.graph_status(studio.id)
    assert (status.dirty, status.missing_outputs) == (["body"], ["body"])
    with pytest.raises(DomainError) as error:
        studio.jobs.submit(JobRequest.model_validate(studio.node_job("export")))
    assert error.value.code == "inputs_dirty"
    # Rebuilding the same inputs restores the file, and the node after it stays valid.
    assert build("body").status == "succeeded"
    status = studio.service.graph_status(studio.id)
    assert (status.dirty, status.missing_outputs) == ([], [])
