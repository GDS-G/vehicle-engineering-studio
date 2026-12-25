"""Assembly concerns, tried on invented parts with one planted fault each."""

import importlib.util
import json
import math
import os
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from ves.assembly import Assembly, PartDefinition, PartInstance, Transform
from ves.cad.report import CadError
from ves.mesh import quality
from ves.mesh.bridge import BridgeError
from ves.mesh.quality import Accepted, check_assembly
from ves.mesh.tessellate import PartShape

pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


@pytest.fixture(scope="module")
def blender():
    if not os.environ.get("VES_BLENDER_PATH"):
        if os.environ.get("VES_REQUIRE_BLENDER"):
            pytest.fail("VES_REQUIRE_BLENDER is set but VES_BLENDER_PATH is not")
        pytest.skip("VES_BLENDER_PATH is not set; see docs/runbooks/blender.md")


def block(low, high):
    from build123d import Align, Box, Pos

    size = [b - a for a, b in zip(low, high, strict=True)]
    return Pos(*low) * Box(*size, align=(Align.MIN, Align.MIN, Align.MIN))


def scene(hidden=(), **shapes):
    parts, instances, supplied = [], [], {}
    for number, (name, shape) in enumerate(shapes.items(), 1):
        shape, pose = shape if isinstance(shape, tuple) else (shape, Transform())
        part = PartDefinition(
            part_id=UUID(int=number),
            revision=1,
            slug=name,
            family="synthetic",
            generator="tests",
            generator_version="1",
            geometry_kind="cad",
            unknown_reasons={"bounds": "Synthetic", "mass_kg": "Synthetic"},
            provenance="Synthetic quality fixture",
        )
        parts.append(part)
        supplied[part.part_id, 1] = PartShape(shape)
        instances.append(
            PartInstance(
                instance_id=UUID(int=100 + number),
                slug=name,
                part_id=part.part_id,
                part_revision=1,
                transform=pose,
                visible=name not in hidden,
            )
        )
    return Assembly(parts=parts, instances=instances), supplied


def found(report, assembly):
    """rule -> sets of slugs."""
    slug = {str(i.instance_id): i.slug for i in assembly.instances}
    result = {}
    for concern in report["open_concerns"]:
        assert concern["adds"] == quality.ADDS[concern["rule"]]
        result.setdefault(concern["rule"], []).append({slug[i] for i in concern["instances"]})
    return result


def place(concern):
    bounds = concern["place"]
    return pytest.approx([*bounds["minimum_mm"], *bounds["maximum_mm"]], abs=1e-4)


def accept(rule, number, **more):
    entry = {"rule": rule, "part_id": UUID(int=number), "reason": "Known", "source": "person"}
    return Accepted(**entry | more)


def bar(axis, x, y, z):
    """A square bar that stands on its edge, so that two crossing ones are closest edge to edge."""
    from build123d import Box, Pos, Rot

    turn, size = (Rot(45, 0, 0), (200, 10, 10)) if axis == "x" else (Rot(0, 45, 0), (10, 200, 10))
    return Pos(x, y, z) * turn * Box(*size)


PLATE = ((-250, -150, 0), (250, 150, 20))


def test_floating_parts_are_found_and_close_ones_are_not(blender, tmp_path):
    half = 5 * math.sqrt(2)
    assembly, shapes = scene(
        plate=block(*PLATE),
        post=block((100, 100, 20), (130, 130, 120)),
        near=block((-200, -100, 23.8), (-150, -50, 60)),
        far=block((-100, -100, 24.3), (-60, -60, 60)),
        lower=bar("x", -100, 50, 20 + half),
        upper=bar("y", -103.3, 50, 20 + 3 * half + 3.8),
    )
    report = check_assembly(assembly, shapes, tmp_path / "out")
    assert found(report, assembly) == {"floating": [{"far"}]}
    (concern,) = report["open_concerns"]
    assert place(concern) == [-100, -100, 24.3, -60, -60, 60]
    assert concern["nearest"]["instance"] == str(UUID(int=101))
    assert concern["nearest"]["gap_mm"] == pytest.approx(4.3, abs=1e-3)
    assert concern["message"].endswith("The nearest part is plate, 4.3 mm away")
    assert report["status"] == "done" and report["checked_instances"] == 6


@pytest.mark.parametrize("gap", [6.0, 47.0, 900.0])
def test_floating_part_names_its_nearest_neighbour(blender, tmp_path, gap):
    # Two crossed bars are nearest in the middle of two edges, far from every corner.
    half = 5 * math.sqrt(2)
    assembly, shapes = scene(
        lower=bar("x", 0, 0, 0),
        upper=bar("y", 31, 7, 2 * half + gap),
        beside=block((0, 300, 0), (2000, 400, 10)),
        ring=block((0, 300, 10), (10, 310, 20)),
    )
    report = check_assembly(assembly, shapes, tmp_path / "out")
    slug = {str(i.instance_id): i.slug for i in assembly.instances}
    near = {slug[c["instances"][0]]: c["nearest"] for c in report["open_concerns"]}
    assert set(near) == {"lower", "upper"}
    assert slug[near["upper"]["instance"]] == "lower"
    assert near["upper"]["gap_mm"] == pytest.approx(gap, rel=0.01)
    # With the upper bar far away, the lower one is nearest to the block.
    assert slug[near["lower"]["instance"]] == ("upper" if gap < 100 else "beside")
    assert near["lower"]["gap_mm"] == pytest.approx(min(gap, 300 - half), rel=0.01)


def test_accepted_floating_parts_stay_in_sight_and_open_again(blender, tmp_path):
    assembly, shapes = scene(
        plate=block(*PLATE),
        tyre=block((0, 0, 60), (50, 50, 90)),
        rim=block((0, 0, 90), (50, 50, 95)),
        lamp=block((100, 100, 32), (120, 120, 40)),
    )

    def check(name, *entries):
        return check_assembly(assembly, shapes, tmp_path / name, accepted=entries)

    entry = {"gap_mm": 40.9, "waits_for": ("wheel-hub",)}
    tyre, rim = accept("floating", 2, **entry), accept("floating", 3, **entry)
    lamp = accept("floating", 4, gap_mm=12, waits_for=("lamp-holder",))
    report = check("known", tyre, rim, lamp)
    assert (report["open_count"], report["accepted_count"]) == (0, 2)
    group = next(c for c in report["accepted_concerns"] if len(c["instances"]) == 2)
    assert [e["part_id"] for e in group["accepted"]] == [str(UUID(int=n)) for n in (2, 3)]
    assert group["nearest"]["gap_mm"] == pytest.approx(40, abs=1e-3)
    # One entry does not cover the whole group, and another distance or the awaited part opens it.
    moved = accept("floating", 4, gap_mm=13.1, waits_for=("lamp-holder",))
    arrived = accept("floating", 4, gap_mm=12, waits_for=("lamp-holder", "rim"))
    assert found(check("half", tyre, lamp), assembly) == {"floating": [{"tyre", "rim"}]}
    for name, changed, why in (("moved", moved, "now 12.0 mm"), ("arrived", arrived, "rim")):
        (concern,) = check(name, tyre, rim, changed)["open_concerns"]
        assert why in concern["reopened"] and concern["message"].startswith("lamp")


@pytest.mark.parametrize(
    "rule, more",
    [
        ("overlap", {}),
        ("floating", {}),
        ("floating", {"gap_mm": 5}),
        ("floating", {"waits_for": ("hub",)}),
        ("not-visible", {"gap_mm": 5}),
        ("not-visible", {"reason": " "}),
        ("not-visible", {"source": "ai-client"}),
        ("not-visible", {"part_id": "*"}),
    ],
)
def test_unusable_acceptance_is_refused(rule, more):
    with pytest.raises(ValidationError):
        accept(rule, 1, **more)


def test_small_shared_faces_of_large_triangles_are_found(blender, tmp_path):
    # The tops share a corner of 6 x 5 mm, far from the middle of every triangle.
    assembly, shapes = scene(
        plate=block(*PLATE),
        flush=block((244, 145, 5), (600, 700, 20)),
        resting=block((-250, -150, 20), (0, 0, 40)),
    )
    report = check_assembly(assembly, shapes, tmp_path / "out")
    (concern,) = [c for c in report["open_concerns"] if c["rule"] == "coincident-faces"]
    assert concern["area_mm2"] == pytest.approx(30, abs=1e-3)
    assert place(concern) == [244, 145, 20, 250, 150, 20]
    assert found(report, assembly) == {"coincident-faces": [{"plate", "flush"}]}
    scan = json.loads((tmp_path / "out" / "scan.json").read_text("utf-8"))
    contact = {tuple(c["instances"]): c for c in scan["coincident"]}
    rests = contact[str(UUID(int=101)), str(UUID(int=103))]
    # Its two sides at the rim of the plate do not count, because they only meet along a line.
    assert rests["facing_mm2"] == pytest.approx(250 * 150, abs=1e-2)


def test_parts_that_cannot_be_seen_are_found(blender, tmp_path):
    from build123d import Sphere

    outer, room = block((0, 0, 0), (100, 100, 100)), block((10, 10, 10), (90, 90, 90))
    window = block((40, 40, 80), (60, 60, 120))
    closed, opened = (outer - room).solid(), (outer - room - window).solid()
    ball = block((30, 30, 10), (70, 70, 50))
    for name, case, expected in (("closed", closed, [{"ball"}]), ("open", opened, None)):
        assembly, shapes = scene(case=case, ball=ball)
        report = check_assembly(assembly, shapes, tmp_path / name)
        assert found(report, assembly).get("not-visible") == expected
        for concern in report["open_concerns"]:
            assert place(concern) == [30, 30, 10, 70, 70, 50]
        assert report["open_count"] == len(expected or [])
    # Accepting a part that can be seen changes nothing.
    assembly, shapes = scene(case=closed, ball=ball)
    entries = [accept("not-visible", 2), accept("not-visible", 1)]
    report = check_assembly(assembly, shapes, tmp_path / "accepted", accepted=entries)
    (known,) = report["accepted_concerns"]
    assert known["accepted"][0]["reason"] == "Known" and known["message"].startswith("ball")
    assert (report["open_count"], report["accepted_count"]) == (0, 1)
    # In solid material it cannot be seen either, and without CAD output it stays unmeasured.
    assembly, shapes = scene(case=Sphere(100), ball=Sphere(20))
    report = check_assembly(assembly, shapes, tmp_path / "solid")
    assert found(report, assembly) == {"not-visible": [{"ball"}]}
    assert [p["reason"] for p in report["unmeasured_pairs"]] == ["no_cad_output"]


def cad_part(folder, number, low, high):
    """A block built by the CAD worker, with its output folder."""
    from ves.cad.worker import run_recipe

    recipe = json.loads(Path("fixtures/cad/box.json").read_text("utf-8"))
    size = [b - a for a, b in zip(low, high, strict=True)]
    profile = {"kind": "rectangle", "width": size[0], "height": size[1]}
    middle = [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]]
    step = {"id": "body", "op": "extrude", "profile": profile, "distance": size[2]}
    step["placement"] = {"translation_mm": middle, "rotation_xyzw": [0, 0, 0, 1]}
    recipe |= {"part_id": str(UUID(int=number)), "steps": [step], "sockets": []}
    recipe |= {"expected_solids": 1}
    run_recipe(recipe, folder)
    return folder


def test_overlaps_are_measured_on_the_cad_solids(blender, tmp_path):
    from ves.assembly import world_transforms

    boxes = {
        "plate": PLATE,
        "sunk": ((-100, -100, 19), (-50, -50, 60)),
        "resting": ((100, 100, 20), (140, 140, 60)),
        "buried": ((-10, -10, 5), (10, 10, 15)),
        "turned": ((-20, -20, 0), (20, 20, 30)),
    }
    half = math.sqrt(0.5)
    # Turned by 90 degrees about X it stands 5 mm deep in the end of the plate at x = 250.
    pose = Transform(translation_mm=(265, 0, 0), rotation_xyzw=(half, 0, 0, half))
    shapes = {n: block(*b) for n, b in boxes.items()}
    shapes["turned"] = (shapes["turned"], pose)
    assembly, supplied = scene(**shapes)
    folders = {
        (UUID(int=n), 1): cad_part(tmp_path / name, n, *box)
        for n, (name, box) in enumerate(boxes.items(), 1)
    }
    assert world_transforms(assembly)[UUID(int=105)] == pose
    report = check_assembly(assembly, supplied, tmp_path / "out", parts=folders, fit_workers=2)
    seen = found(report, assembly)
    assert sorted(map(sorted, seen["overlap"])) == [["plate", "sunk"], ["plate", "turned"]]
    assert seen["inside-part"] == [{"plate", "buried"}]
    assert seen["coincident-faces"] == [{"plate", "turned"}]  # Their tops are flush.
    assert seen["not-visible"] == [{"buried"}]
    assert len(seen) == 4
    volumes = {
        c["message"]: c["overlap_mm3"] for c in report["open_concerns"] if "overlap_mm3" in c
    }
    assert volumes["plate and sunk overlap"] == pytest.approx(2500, rel=1e-6)
    assert volumes["buried is inside the material of plate"] == pytest.approx(4000, rel=1e-6)
    # The plate reaches 5 mm into it, over its 30 mm along Y and all 20 mm of the plate.
    (deep,) = [c for c in report["open_concerns"] if c["message"] == "plate and turned overlap"]
    assert place(deep) == [245, -30, 0, 250, 0, 20]  # In the vehicle frame, not the part's own.
    assert volumes["plate and turned overlap"] == pytest.approx(5 * 30 * 20, rel=1e-6)
    assert report["unmeasured_pairs"] == [] and report["measured_pairs"] == 4


def test_a_pair_that_cannot_be_measured_does_not_stop_the_rest(blender, tmp_path, monkeypatch):
    def refuse(*_folders, **_options):
        raise CadError("kernel_error", "No result")

    monkeypatch.setattr(quality, "measure_fit", refuse)
    assembly, shapes = scene(
        plate=block(*PLATE),
        sunk=block((0, 0, 10), (20, 20, 40)),
        far=block((0, 0, 100), (20, 20, 120)),
    )
    folders = dict.fromkeys(shapes, tmp_path)
    report = check_assembly(assembly, shapes, tmp_path / "out", parts=folders)
    assert [p["reason"] for p in report["unmeasured_pairs"]] == ["kernel_error"]
    assert found(report, assembly) == {"floating": [{"far"}], "not-measured": [{"plate", "sunk"}]}
    (failed,) = [c for c in report["open_concerns"] if c["rule"] == "not-measured"]
    assert place(failed) == [0, 0, 20, 20, 20, 20]  # Where the surfaces cross.
    assert report["open_count"] == 2


def test_cancelling_and_the_time_limit_reach_the_measurements(blender, tmp_path, monkeypatch):
    def stopped(*_folders, **_options):
        raise CadError("cancelled", "Stopped by the caller")

    monkeypatch.setattr(quality, "measure_fit", stopped)
    assembly, shapes = scene(plate=block(*PLATE), sunk=block((0, 0, 10), (20, 20, 40)))
    folders = dict.fromkeys(shapes, tmp_path)
    with pytest.raises(CadError):
        check_assembly(assembly, shapes, tmp_path / "out", parts=folders)
    report = json.loads((tmp_path / "out" / "report.json").read_text("utf-8"))
    assert report["status"] == "fail" and report["code"] == "cancelled"

    items = {i.instance_id: i for i in assembly.instances}
    pairs = [{"instances": [str(UUID(int=101)), str(UUID(int=102))], "place": None}]
    late = quality._measure_pairs(pairs, items, {}, folders, 0, None, 1)
    assert late == ([], [{"instances": pairs[0]["instances"], "reason": "timeout"}])


def test_triangles_without_area_are_a_concern(blender, tmp_path, monkeypatch):
    real = quality.build_job

    def damaged(*arguments):
        job = real(*arguments)
        job.parts[0].triangles[2] = job.parts[0].triangles[1]
        return job

    monkeypatch.setattr(quality, "build_job", damaged)
    moved = Transform(translation_mm=(1000, 0, 0))
    assembly, shapes = scene(plate=(block(*PLATE), moved))
    report = check_assembly(assembly, shapes, tmp_path / "out")
    (concern,) = report["open_concerns"]
    assert concern["rule"] == "zero-area" and concern["instances"] == [str(UUID(int=101))]
    low, high = (concern["place"][k] for k in ("minimum_mm", "maximum_mm"))
    assert 750 <= low[0] <= high[0] <= 1250 and low != high


def test_hidden_instances_are_left_out(blender, tmp_path):
    assembly, shapes = scene(
        hidden={"far"}, plate=block(*PLATE), far=block((0, 0, 100), (20, 20, 120))
    )
    report = check_assembly(assembly, shapes, tmp_path / "out")
    assert report["open_concerns"] == [] and report["skipped_instances"] == 1


def test_unusable_requests_and_cancelling(blender, tmp_path):
    assembly, shapes = scene(plate=block(*PLATE))
    for name in ("floating_mm", "coincident_mm", "timeout"):
        with pytest.raises(ValueError, match=name):
            check_assembly(assembly, shapes, tmp_path / "out", **{name: 0})
    for name, values in (
        ("fit_workers", (0, 9, 1.5, True)),
        ("accepted", ([accept("not-visible", 77)], [accept("not-visible", 1)] * 2)),
    ):
        for value in values:
            with pytest.raises(ValueError, match=name):
                check_assembly(assembly, shapes, tmp_path / "out", **{name: value})
    empty, shapes = scene(hidden={"plate"}, plate=block(*PLATE))
    with pytest.raises(ValueError, match="no visible"):
        check_assembly(empty, shapes, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    with pytest.raises(BridgeError) as stopped:
        check_assembly(assembly, shapes, tmp_path / "out", cancelled=lambda: True)
    assert stopped.value.code == "cancelled"
