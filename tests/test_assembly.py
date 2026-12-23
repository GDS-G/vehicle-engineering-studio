"""Synthetic wheel-on-hub fixture. Dimensions are test values, not a vehicle design."""

import json
import math
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ves.assembly import Transform, compose, world_transforms
from ves.contracts import OPERATIONS, Command, CreateProject
from ves.service import DomainError, ProjectService

QUARTER = math.sqrt(0.5)
YAW_90 = (0.0, 0.0, QUARTER, QUARTER)  # +90 degrees about Z takes +X to +Y.


def socket(name, role, mates_with, at=(0, 0, 0), q=(0, 0, 0, 1)):
    return {
        "socket_id": str(uuid4()),
        "name": name,
        "role": role,
        "interface_type": "hub-5x112",
        "mates_with": [mates_with],
        "transform": {"translation_mm": at, "rotation_xyzw": q},
        "position_tolerance_mm": 1.0,
        "angle_tolerance_rad": math.radians(1),
    }


def part(slug, sockets=(), **changes):
    return {
        "part_id": str(uuid4()),
        "revision": 1,
        "slug": slug,
        "family": "fixture",
        "generator": "manual",
        "generator_version": "1",
        "geometry_kind": "cad",
        "unknown_reasons": {"bounds": "No solid yet", "mass_kg": "Not weighed"},
        "sockets": list(sockets),
        "provenance": "Synthetic test part",
        **changes,
    }


def instance(slug, definition, parent=None, at=(0, 0, 0), q=(0, 0, 0, 1)):
    return {
        "instance_id": str(uuid4()),
        "slug": slug,
        "part_id": definition["part_id"],
        "part_revision": definition["revision"],
        "parent_id": parent and parent["instance_id"],
        "transform": {"translation_mm": at, "rotation_xyzw": q},
    }


class Editor:
    def __init__(self, root):
        self.service = ProjectService(root)
        self.id = self.service.create_project(
            CreateProject(name="Assembly", creation_key="a")
        ).project_id
        self.revision = 0

    def command(self, operation, args, **changes):
        return Command.model_validate(
            {
                "schema_version": "1.1",
                "project_id": self.id,
                "base_revision": self.revision,
                "idempotency_key": str(uuid4()),
                "operation": operation,
                "args": args,
                **changes,
            }
        )

    def do(self, operation, args, **changes):
        result = self.service.submit(self.command(operation, args, **changes))
        self.revision = result.new_revision
        return result.snapshot


@pytest.fixture
def editor(tmp_path):
    return Editor(tmp_path / "projects")


@pytest.fixture
def wheel(editor):
    """Knuckle turned 90 degrees at (100, 0, 0); its hub face is 50 mm along local +X."""
    hub = part("knuckle", [socket("hub-face", "hub", "wheel", (50, 0, 0))])
    rim = part("rim", [socket("wheel-face", "wheel", "hub")])
    editor.do("define_part", hub)
    editor.do("define_part", rim)
    knuckle = instance("knuckle-fl", hub, at=(100, 0, 0), q=YAW_90)
    editor.do("attach_component", knuckle)
    mounted = instance("rim-fl", rim, knuckle, at=(50, 0, 0))
    editor.do("attach_component", mounted)
    mate = {
        "mate_id": str(uuid4()),
        "a": {
            "instance_id": knuckle["instance_id"],
            "socket_id": hub["sockets"][0]["socket_id"],
        },
        "b": {
            "instance_id": mounted["instance_id"],
            "socket_id": rim["sockets"][0]["socket_id"],
        },
    }
    editor.do("connect_sockets", mate)
    return {"hub": hub, "rim": rim, "knuckle": knuckle, "mounted": mounted, "mate": mate}


def test_compose_order_and_direction():
    outer = Transform(translation_mm=(100, 0, 0), rotation_xyzw=YAW_90)
    inner = Transform(translation_mm=(50, 0, 7))
    result = compose(outer, inner)
    assert result.translation_mm == pytest.approx((100, 50, 7))
    assert result.rotation_xyzw == pytest.approx(YAW_90)


def test_world_pose_and_clean_mate(editor, wheel):
    snapshot = editor.service.get_project(editor.id)
    world = {str(k): v for k, v in world_transforms(snapshot.assembly).items()}
    assert world[wheel["mounted"]["instance_id"]].translation_mm == pytest.approx((100, 50, 0))
    assert editor.service.inspect(editor.id) == []


@pytest.mark.parametrize(
    ("at", "q", "rule", "measured"),
    [
        ((53, 4, 0), (0, 0, 0, 1), "socket-position", 5.0),
        ((50, 0, 0), (math.sin(0.05), 0, 0, math.cos(0.05)), "socket-angle", 0.1),
        # q and -q are the same orientation, so only the 0.1 rad tilt may be reported.
        ((50, 0, 0), (-math.sin(0.05), 0, 0, -math.cos(0.05)), "socket-angle", 0.1),
    ],
)
def test_misfit_is_measured(editor, wheel, at, q, rule, measured):
    moved = {**wheel["mounted"], "transform": {"translation_mm": at, "rotation_xyzw": q}}
    editor.do("attach_component", moved)
    (finding,) = editor.service.inspect(editor.id)
    assert finding.rule == rule and finding.severity == "error"
    assert finding.measured == pytest.approx(measured)


def test_open_socket_reported_after_detach(editor, wheel):
    snapshot = editor.do("detach_component", {"instance_id": wheel["mounted"]["instance_id"]})
    assert snapshot.assembly.mates == []
    (finding,) = editor.service.inspect(editor.id)
    assert (finding.rule, finding.severity) == ("socket-open", "warning")


def test_detach_keeps_children_safe(editor, wheel):
    with pytest.raises(DomainError, match="child instances"):
        editor.do("detach_component", {"instance_id": wheel["knuckle"]["instance_id"]})
    with pytest.raises(DomainError) as missing:
        editor.do("detach_component", {"instance_id": str(uuid4())})
    assert missing.value.status == 404


def test_part_revisions_are_immutable_and_sequential(editor, wheel):
    for revision in (1, 3):
        with pytest.raises(DomainError, match="next is 2"):
            editor.do("define_part", {**wheel["rim"], "revision": revision})
    snapshot = editor.do("define_part", {**wheel["rim"], "revision": 2, "slug": "rim-b"})
    pinned = next(i for i in snapshot.assembly.instances if i.slug == "rim-fl")
    assert pinned.part_revision == 1


def test_rejected_edit_leaves_revision_unchanged(editor, wheel):
    before = editor.revision
    cycle = {**wheel["knuckle"], "parent_id": wheel["mounted"]["instance_id"]}
    orphan = instance("orphan", part("never-defined"))
    second = {**wheel["mate"], "mate_id": str(uuid4())}
    for operation, args, reason in (
        ("attach_component", cycle, "cycle"),
        ("attach_component", orphan, "unknown part revision"),
        ("attach_component", {**wheel["mounted"], "instance_id": str(uuid4())}, "Duplicate"),
        ("connect_sockets", second, "already mated"),
    ):
        with pytest.raises(DomainError, match=reason) as error:
            editor.do(operation, args)
        assert error.value.status == 422
    assert editor.service.get_project(editor.id).revision == before


def test_incompatible_sockets_rejected(editor, wheel):
    other = part("flange", [socket("flange-face", "flange", "wheel")])
    editor.do("define_part", other)
    placed = instance("flange", other)
    editor.do("attach_component", placed)
    spare = instance("rim-spare", wheel["rim"])
    editor.do("attach_component", spare)
    with pytest.raises(DomainError, match="incompatible roles"):
        editor.do(
            "connect_sockets",
            {
                "mate_id": str(uuid4()),
                "a": {
                    "instance_id": placed["instance_id"],
                    "socket_id": other["sockets"][0]["socket_id"],
                },
                "b": {
                    "instance_id": spare["instance_id"],
                    "socket_id": wheel["rim"]["sockets"][0]["socket_id"],
                },
            },
        )


def joint(child, **changes):
    return {
        "joint_id": str(uuid4()),
        "slug": "spin-fl",
        "kind": "revolute",
        "child_instance_id": child["instance_id"],
        "axis": (0, 1, 0),
        "minimum": -math.pi,
        "maximum": math.pi,
        "rest": 0,
        **changes,
    }


def test_joint_round_trip_and_root_rejected(editor, wheel):
    snapshot = editor.do("define_joint", joint(wheel["mounted"], drive_channel="wheel.fl"))
    assert snapshot.assembly.joints[0].drive_channel == "wheel.fl"
    with pytest.raises(DomainError, match="needs a parent"):
        editor.do("define_joint", joint(wheel["knuckle"], slug="root"))
    with pytest.raises(DomainError, match="Duplicate joint for instance"):
        editor.do("define_joint", joint(wheel["mounted"], slug="second"))


@pytest.mark.parametrize(
    "change",
    [
        {"axis": (0, 2, 0)},
        {"axis": None},
        {"rest": 4},
        {"minimum": 0, "maximum": 0},
        {"kind": "fixed"},
        {"maximum": float("inf")},
    ],
)
def test_invalid_joints(editor, wheel, change):
    with pytest.raises(ValidationError):
        editor.command("define_joint", joint(wheel["mounted"], **change))


@pytest.mark.parametrize(
    "change",
    [
        {"unknown_reasons": {}},
        {"mass_kg": 12.0},  # The unknown reason is now stale.
        {"parameters": {"tire_aspect": None}},
        {"bounds": {"minimum_mm": (1, 0, 0), "maximum_mm": (0, 0, 0)}},
        {"artifacts": [{"role": "step", "artifact_id": "../rim.step"}]},
        {"revision": 0},
        {"parameters": {"nested": {"code": "x"}}},
    ],
)
def test_invalid_parts(editor, change):
    with pytest.raises(ValidationError):
        editor.command("define_part", part("rim", **change))


def test_parameter_types_survive_storage(editor):
    values = {"spokes": 5, "offset_mm": 45.0, "forged": True, "finish": "5"}
    snapshot = editor.do("define_part", part("rim", parameters=values))
    stored = snapshot.assembly.parts[0].parameters
    assert stored == values
    assert [type(v) for v in stored.values()] == [int, float, bool, str]


def test_scaled_rotation_rejected():
    with pytest.raises(ValidationError):
        Transform(rotation_xyzw=(0, 0, 0, 2))


def test_material_slot_must_exist(editor):
    material = {
        "material_id": str(uuid4()),
        "slug": "paint",
        "base_color_rgba": (0.1, 0.2, 0.6, 1),
    }
    painted = part(
        "hood", material_slots=[{"name": "skin", "material_id": material["material_id"]}]
    )
    with pytest.raises(DomainError, match="unknown material"):
        editor.do("define_part", painted)
    editor.do("define_material", material)
    assert editor.do("define_part", painted).assembly.parts[0].slug == "hood"


def test_assembly_operations_need_1_1(editor):
    old = {op for op, (_, since) in OPERATIONS.items() if since == "1.0"}
    assert old == {"set_vehicle_spec", "create_checkpoint"}
    with pytest.raises(ValidationError, match="needs schema_version 1.1"):
        editor.command("define_part", part("rim"), schema_version="1.0")


def store_version(service):
    with service._connect() as db:
        return db.execute("PRAGMA user_version").fetchone()[0]


def test_1_0_store_and_receipt_still_work(editor):
    """Rewrite rows to the exact 1.0 shape, which has no assembly key."""
    command = editor.command("create_checkpoint", {"label": "Old"}, schema_version="1.0")
    editor.service.submit(command)
    with editor.service._connect() as db:
        for table, column in (("revisions", "snapshot"), ("receipts", "result")):
            for row, text in db.execute(f"SELECT rowid,{column} FROM {table}").fetchall():
                data = json.loads(text)
                assert data.get("snapshot", data).pop("assembly") is None
                db.execute(f"UPDATE {table} SET {column}=? WHERE rowid=?", (json.dumps(data), row))
    reopened = ProjectService(editor.service.root)
    assert store_version(reopened) == 1
    assert reopened.submit(command).replayed
    assert reopened.get_project(editor.id).schema_version == "1.0"
    editor.revision = 1
    snapshot = editor.do("define_part", part("rim"))
    assert snapshot.schema_version == "1.1" and len(snapshot.checkpoints) == 1
    assert reopened.get_project(editor.id, 1).assembly is None
    assert store_version(ProjectService(editor.service.root)) == 2


def test_failed_and_dry_edits_do_not_upgrade_store(editor):
    editor.do("define_part", part("rim"), dry_run=True)
    with pytest.raises(DomainError):
        editor.do("attach_component", instance("x", part("none")))
    assert store_version(editor.service) == 1
