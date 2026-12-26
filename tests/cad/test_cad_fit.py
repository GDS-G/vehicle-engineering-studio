"""Fit measurements on invented shapes whose gap and overlap are known without the kernel."""

import itertools
import json
import math
import shutil
import subprocess
import sys

import pytest

from ves.assembly import Transform
from ves.cad import CadError
from ves.cad.fit import (
    FitMeasurement,
    LineMeasurement,
    Seam,
    SeamLine,
    SeamMeasurement,
    measure_fit,
)
from ves.cad.fixtures import fixture_text
from ves.cad.worker import load_recipe, run_recipe


def test_import_does_not_load_the_kernel():
    code = "import sys, ves.cad.fit; assert not {'OCP', 'build123d', 'numpy'} & set(sys.modules)"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_result_must_agree_with_its_state():
    good = {
        "state": "apart",
        "gap_mm": 2,
        "closest_mm": [(0, 0, 0), (2, 0, 0)],
        "overlap_mm3": 0,
        "overlap_bounds": None,
    }
    box = {"minimum_mm": (0, 0, 0), "maximum_mm": (1, 1, 1)}
    FitMeasurement.model_validate(good)
    for wrong in (
        {"gap_mm": 0},
        {"gap_mm": math.nan},
        {"state": "touching"},
        {"state": "overlapping"},
        {"overlap_mm3": 1},
        {"overlap_mm3": 1, "overlap_bounds": box},
        {"state": "overlapping", "overlap_mm3": 1},
    ):
        with pytest.raises(ValueError):
            FitMeasurement.model_validate({**good, **wrong})


def test_seam_result_must_agree_with_itself():
    seam = {
        "smallest_mm": 0,
        "largest_mm": 1,
        "largest_at_mm": (0, 0, 0),
        "points": 9,
        "reach_mm": 2,
        "within_limit": True,
    }
    empty = {"reason": "No mesh"}
    SeamMeasurement.model_validate(seam)
    SeamMeasurement.model_validate(empty)
    for wrong in (
        {**seam, "largest_mm": None},
        {**seam, "smallest_mm": 2},
        {**seam, "points": 0},
        {**seam, "reason": "No mesh"},
        {**empty, "within_limit": True},
        {**empty, "points": 3},
        {},
    ):
        with pytest.raises(ValueError):
            SeamMeasurement.model_validate(wrong)
    overlap = {
        "state": "overlapping",
        "gap_mm": 0,
        "closest_mm": [(0, 0, 0), (0, 0, 0)],
        "overlap_mm3": 1,
        "overlap_bounds": {"minimum_mm": (0, 0, 0), "maximum_mm": (1, 1, 1)},
    }
    FitMeasurement.model_validate({**overlap, "seam": {**seam, "within_limit": False}})
    with pytest.raises(ValueError):
        FitMeasurement.model_validate({**overlap, "seam": seam})


pytest.importorskip("build123d")


def shapes():
    from build123d import Box, Cylinder, Pos, Rot, Sphere, Torus

    def cube(x=0.0, turn=0.0, y=0.0):
        return Pos(x, y, 0) * Rot(0, 0, turn) * Box(10, 10, 10)

    root = math.sqrt(2)
    lens = math.pi * (4 * 5 + 8) * (2 * 5 - 8) ** 2 / 12  # two 5 mm balls, 8 mm apart
    return {
        "faces": (cube(), cube(30), "apart", 20, 0),
        "small gap": (cube(), cube(10.01), "apart", 0.01, 0),
        "edge to face": (cube(), cube(30, 45), "apart", 25 - 5 * root, 0),
        "crossed edges": (
            Rot(0, 45, 0) * Box(10, 10, 10), cube(30, 45), "apart", 30 - 10 * root, 0
        ),
        "balls": (Sphere(5), Pos(30, 1, 2) * Sphere(7), "apart", math.sqrt(905) - 12, 0),
        "crossed rods": (
            Cylinder(5, 60), Pos(20, 0, 3) * Rot(90, 0, 0) * Cylinder(6, 60), "apart", 9, 0
        ),
        "ball in a ring's hole": (Torus(30, 5), Pos(3, 0, 0) * Sphere(8), "apart", 14, 0),
        "pin in a hole": (
            Box(50, 50, 2) - Cylinder(10, 9), Cylinder(9.5, 30), "apart", 0.5, 0
        ),
        "shared face": (cube(), cube(10), "touching", 0, 0),
        "shared edge": (cube(), cube(10, 0, 10), "touching", 0, 0),
        "ball on a face": (cube(), Pos(10, 0, 0) * Sphere(5), "touching", 0, 0),
        "crossing cubes": (cube(), cube(9), "overlapping", 0, 100),
        "crossing balls": (Sphere(5), Pos(8, 0, 0) * Sphere(5), "overlapping", 0, lens),
        "thin overlap": (cube(), cube(9.99), "overlapping", 0, 1),
        "ball inside": (
            Box(100, 100, 100), Pos(20, 0, 0) * Sphere(7), "b_inside_a", 23, 4 / 3 * math.pi * 343
        ),
        "inside, on a face": (Pos(0, 0, 5) * Box(4, 4, 10), Pos(0, 0, 20) * Box(40, 40, 40),
                              "a_inside_b", 0, 160),
        "same place": (cube(), cube(), "a_inside_b", 0, 1000),
    }  # fmt: skip


CASES = [
    "faces", "small gap", "edge to face", "crossed edges", "balls", "crossed rods",
    "ball in a ring's hole", "pin in a hole", "shared face", "shared edge", "ball on a face",
    "crossing cubes", "crossing balls", "thin overlap", "ball inside", "inside, on a face",
    "same place",
]  # fmt: skip


def measure_shapes(a, b) -> FitMeasurement:
    from ves.cad.fit_kernel import measure_solids

    return FitMeasurement.model_validate(measure_solids(list(a.solids()), list(b.solids())))


@pytest.mark.parametrize("name", CASES)
def test_known_gaps_and_overlaps(name):
    known = shapes()
    assert list(known) == CASES
    a, b, state, gap, overlap = known[name]
    found = measure_shapes(a, b)
    assert found.state == state
    assert found.gap_mm == pytest.approx(gap, abs=1e-6)
    assert found.overlap_mm3 == pytest.approx(overlap, rel=1e-6, abs=1e-9)
    assert math.dist(*found.closest_mm) == pytest.approx(gap, abs=1e-6)
    # Order must not matter.
    turned = measure_shapes(b, a)
    if name != "same place":
        swap = {"a_inside_b": "b_inside_a", "b_inside_a": "a_inside_b"}
        assert turned.state == swap.get(state, state)
    assert (turned.gap_mm, turned.overlap_mm3) == pytest.approx((gap, overlap), rel=1e-6, abs=1e-6)


# Two smooth lofts through six-point arc rings: ring, y and half turn about x, every 100 mm in z.
LOFT_A = (
    (((96, 0), (43, 46), (-35, 47), (-75, 0), (-31, -55), (39, -60)), -2, 0.05),
    (((84, 0), (39, 59), (-31, 56), (-80, 0), (-35, -64), (37, -47)), 0, -0.03),
    (((76, 0), (37, 48), (-40, 58), (-64, 0), (-36, -69), (49, -45)), -3, 0.03),
    (((64, 0), (48, 63), (-42, 69), (-82, 0), (-43, -65), (47, -50)), 1, -0.04),
)
LOFT_B = (
    (((87, 0), (44, 47), (-46, 45), (-96, 0), (-36, -47), (42, -55)), -8, 0.03),
    (((95, 0), (39, 62), (-42, 54), (-72, 0), (-31, -48), (47, -45)), 7, -0.06),
    (((75, 0), (42, 62), (-36, 63), (-60, 0), (-36, -59), (36, -62)), 2, -0.02),
    (((73, 0), (46, 47), (-45, 68), (-69, 0), (-49, -69), (33, -63)), -5, 0.06),
)


def loft(rings) -> dict:
    sections = []
    for i, (ring, y, turn) in enumerate(rings):
        pairs = zip(ring[1::2], (*ring[2::2], ring[0]), strict=True)
        segments = [{"kind": "arc", "through": a, "to": b} for a, b in pairs]
        turned = (math.sin(turn), 0, 0, math.cos(turn))
        place = {"translation_mm": (0, y, 100 * i), "rotation_xyzw": turned}
        profile = {"kind": "curve", "start": ring[0], "segments": segments}
        sections.append({"profile": profile, "placement": place})
    return {"op": "loft", "id": "body", "ruled": False, "sections": sections}


def part_recipe(*steps, **changes) -> dict:
    return {**json.loads(fixture_text("box")), "steps": list(steps), "sockets": [], **changes}


def block(size) -> dict:
    profile = {"kind": "rectangle", "width": size, "height": size}
    return {"op": "extrude", "id": "body", "profile": profile, "distance": size}


def loft_pair():
    from build123d import Pos, Rot

    from ves.cad.kernel import evaluate

    first, second = (evaluate(load_recipe(part_recipe(loft(r))))[0] for r in (LOFT_A, LOFT_B))
    return first, (Pos(-141, -58, 142) * Rot(235, 252, 105) * second).solid()


def test_gap_that_the_kernel_misses():
    """The kernel's own search gives 76.06 mm for this pair."""
    from build123d import Compound

    from ves.cad.fit_kernel import _distance

    a, b = loft_pair()
    alone, _ = _distance(Compound(a.faces()).wrapped, Compound(b.faces()).wrapped)
    found = measure_shapes(a, b)
    assert alone > 76
    assert found.gap_mm == pytest.approx(74.8597, abs=1e-3)
    # The proof needs no search: both points lie on their parts.
    assert math.dist(*found.closest_mm) == pytest.approx(found.gap_mm, abs=1e-6)
    for part, point in zip((a, b), found.closest_mm, strict=True):
        assert part.distance_to(point) < 1e-6


def test_point_beside_an_edge_of_a_large_curved_part():
    """For about half of the rays from here one face reaches past the edge, so they count wrong."""
    import random

    from build123d import Pos, Rot, scale

    from ves.cad.kernel import CHECK_CONFIRM_RAYS, _Probe

    whole = scale(loft_pair()[0], 25)
    turned = Pos(177.984, -405.56, -171.78) * Rot(107.062, 155.111, 153.983) * whole
    part = (whole & turned).solids()[0]
    outside = (-322.8616377150445, 1558.781845742539, 1471.3234444761183)
    probe, rng = _Probe([part]), random.Random(3)
    wrong = sum(probe._odd(probe.parts[0], outside, rng) for _ in range(200))
    assert 40 < wrong < 160
    assert not any(probe.holders(outside, rng, CHECK_CONFIRM_RAYS) for _ in range(20))


def test_point_in_line_with_a_face_that_ends_beside_it():
    """Nearly every ray from here hits the extension of a face; only one in a thousand is clear."""
    import random

    from build123d import Pos, Rot, scale

    from ves.cad.kernel import CHECK_CONFIRM_RAYS, _Probe

    whole = scale(loft_pair()[0], 25)
    turned = Pos(472.609, 79.036, 199.212) * Rot(66.926, 357.316, 309.581) * whole
    part = (whole & turned).solids()[0]
    outside = (-1281.6505893576173, -1287.6045552921958, 465.5112175842862)
    probe, rng = _Probe([part]), random.Random(3)
    checked = [probe._checked_odd(probe.parts[0], outside, rng) for _ in range(300)]
    assert sum(clear for _, clear in checked) < 5
    assert sum(odd is not None for odd, _ in checked) > 30
    assert not any(probe.holders(outside, rng, CHECK_CONFIRM_RAYS) for _ in range(20))


def test_uncertain_gap_is_refused(monkeypatch):
    """Without the refining step the meshes still show that the kernel's gap is too large."""
    from ves.cad import fit_kernel

    monkeypatch.setattr(fit_kernel, "STARTS", 0)
    with pytest.raises(CadError, match="uncertain"):
        measure_shapes(*loft_pair())


def test_crossing_parts_with_a_false_small_gap_are_refused(monkeypatch):
    from ves.cad import fit_kernel

    points = ((5, 0, 0), (5.1, 0, 0))
    monkeypatch.setattr(fit_kernel, "skin_gap", lambda a, b: (0.1, points, 0.2))
    a, b, *_ = shapes()["crossing cubes"]
    with pytest.raises(CadError, match="cross"):
        measure_shapes(a, b)


def test_parts_with_several_solids():
    from build123d import Box, Compound, Pos

    shell = Box(20, 20, 20)
    one_in = Compound([(Pos(x, 0, 0) * Box(2, 2, 2)).solid() for x in (0, 50)])
    found = measure_shapes(shell, one_in)
    assert (found.state, found.gap_mm) == ("overlapping", pytest.approx(9))
    assert found.overlap_mm3 == pytest.approx(8)
    assert found.overlap_bounds.maximum_mm == pytest.approx((1, 1, 1))


def test_large_nested_balls_with_an_even_gap():
    """Nearly every triangle is a closest one here. This took over a minute."""
    from build123d import Sphere

    found = measure_shapes(Sphere(150), Sphere(300) - Sphere(153))
    assert (found.state, found.gap_mm) == ("apart", pytest.approx(3, abs=1e-6))


@pytest.fixture(scope="module")
def parts(tmp_path_factory):
    folder = tmp_path_factory.mktemp("parts")
    run_recipe(part_recipe(block(10)), folder / "small")
    run_recipe(part_recipe(block(20), purpose="preliminary_test"), folder / "large")
    return folder


def moved(*xyz) -> Transform:
    return Transform(translation_mm=xyz)


def test_stored_parts_are_measured_where_they_stand(parts):
    small, large = parts / "small", parts / "large"
    before = {p: p.read_bytes() for p in parts.rglob("*") if p.is_file()}
    apart = measure_fit(small, large, placement_b=moved(18, 0, 0))
    assert apart.result.state == "apart"
    assert apart.result.gap_mm == pytest.approx(3, abs=1e-6)
    assert apart.purpose == "preliminary_test"
    assert measure_fit(small, small, placement_b=moved(0, 0, 10)).purpose == "synthetic_test"
    inside = measure_fit(large, small, placement_a=moved(100, 0, 0), placement_b=moved(100, 0, 5))
    assert inside.result.state == "b_inside_a"
    assert inside.result.gap_mm == pytest.approx(5, abs=1e-6)
    turned = Transform(
        translation_mm=(20, 0, 0),
        rotation_xyzw=(0, 0, math.sin(math.pi / 8), math.cos(math.pi / 8)),
    )
    corner = measure_fit(small, small, placement_b=turned)
    assert corner.result.gap_mm == pytest.approx(15 - 5 * math.sqrt(2), abs=1e-6)
    assert {p: p.read_bytes() for p in parts.rglob("*") if p.is_file()} == before


def test_changed_or_missing_parts_are_refused(parts, tmp_path):
    def code(*args, **options):
        with pytest.raises(CadError) as caught:
            measure_fit(*args, **options)
        return caught.value.code

    small, copy = parts / "small", tmp_path / "copy"
    shutil.copytree(small, copy)
    shutil.copy(parts / "large" / "part.brep", copy / "part.brep")
    assert code(small, copy) == "invalid_request"
    (copy / "report.json").write_text("{}", encoding="utf-8")
    assert code(small, copy) == "invalid_request"
    assert code(small, tmp_path / "none") == "file_error"
    assert code(small, small, timeout_s=0) == "invalid_request"
    assert code(small, small, timeout_s=0.01) == "timeout"
    assert code(small, small, cancelled=lambda: True) == "cancelled"


def seam_of(part, other, choose, limit=None, overlap=False) -> SeamMeasurement:
    from ves.cad.fit_kernel import measure_seam

    faces = [face for face in part.faces() if choose(face)]
    return SeamMeasurement.model_validate(measure_seam(faces, list(other.solids()), limit, overlap))


def test_seam_finds_the_largest_distance_of_parts_that_touch():
    from build123d import Box, Cylinder, GeomType, Pos, Rot

    # A plate with one edge on a table, tilted by 2 degrees.
    table, angle = Pos(0, 0, -5) * Box(400, 400, 10), math.radians(2)
    plate = Rot(0, -2, 0) * Pos(50, 0, 1.5) * Box(100, 60, 3)
    seam = seam_of(plate, table, lambda f: f.normal_at().Z < -0.9, limit=0.1)
    assert measure_shapes(table, plate).state == "touching"
    assert seam.smallest_mm == pytest.approx(0, abs=1e-6)
    assert seam.largest_mm == pytest.approx(100 * math.sin(angle), abs=1e-6)
    assert seam.within_limit is False
    # A shaft in a hole that is 1 mm wider in radius, resting on one side.
    hole = Box(60, 60, 40) - Cylinder(20, 40)
    shaft = Pos(1, 0, 0) * Cylinder(19, 40)
    seam = seam_of(shaft, hole, lambda f: f.geom_type == GeomType.CYLINDER, limit=2.001)
    assert measure_shapes(hole, shaft).state == "touching"
    assert (seam.smallest_mm, seam.largest_mm) == pytest.approx((0, 2), abs=1e-4)
    assert seam.within_limit is True
    assert seam.largest_at_mm[0] == pytest.approx(-18, abs=0.02)


def test_seam_points_lie_on_the_face_and_every_place_is_within_reach():
    import random

    from build123d import Box, Cylinder, Pos, Torus, Vertex

    from ves.cad.fit_kernel import _seam_grid

    def off(point, face) -> float:
        return Vertex(*point).distance_to(face)

    curved = Pos(0, 0, 500) * (Cylinder(500, 3) - Cylinder(497, 3)) & Pos(400, 0, 500) * Box(
        400, 300, 10
    )
    rng = random.Random(4)
    for shape in (loft_pair()[0], Torus(40, 9), curved):
        for face in shape.faces():
            points, reach = _seam_grid([face])
            measured = [at for *_, at in points]
            assert 100 < len(measured) <= 1000
            assert reach < 0.2 * face.bounding_box().diagonal
            assert max(off(at, face) for at in measured) < 1e-5
            for _ in range(100):
                place = tuple(face.position_at(rng.random(), rng.random()))
                if off(place, face) < 1e-6:
                    assert min(math.dist(place, at) for at in measured) <= reach


def test_seam_points_cover_a_plate_between_its_holes():
    """The rims of 40 holes alone have more mesh nodes than there are points."""
    from build123d import Box, Compound, Cylinder, GeomType, Pos

    table = Pos(700, 325, -20) * Box(1400, 650, 40) - Pos(1100, 330, -1.5) * Cylinder(200, 3)
    holes = [
        Pos(30 + 45 * i, 30 + 45 * j, 5) * Cylinder(15, 20) for i in range(10) for j in range(4)
    ]
    plate = Pos(700, 325, 5) * Box(1400, 650, 10) - Compound(holes)
    below = seam_of(plate, table, lambda f: f.normal_at().Z < -0.9, limit=0.05)
    assert below.largest_mm == pytest.approx(3, abs=1e-6)
    assert below.within_limit is False
    assert below.reach_mm < 50
    walls = seam_of(plate, table, lambda f: f.geom_type == GeomType.CYLINDER)
    assert walls.points <= 1000
    assert walls.largest_mm == pytest.approx(10, abs=1e-6)


def test_seam_measures_a_wavy_face():
    from build123d import Face, Vector

    from ves.cad.fit_kernel import _seam_grid

    grid = [
        [Vector(10 * i, 10 * j, 4 * math.sin(1.1 * i) * math.cos(0.9 * j)) for j in range(41)]
        for i in range(41)
    ]
    points, reach = _seam_grid([Face.make_surface_from_array_of_points(grid)])
    assert 100 < len(points) <= 1000
    assert reach < 30


def test_seam_with_too_few_points_gives_no_answer(monkeypatch):
    from build123d import Box, Pos

    from ves.cad import fit_kernel

    monkeypatch.setattr(fit_kernel, "SEAM_POINTS", 3)
    seam = seam_of(Pos(0, 0, 10) * Box(10, 10, 10), Box(10, 10, 10), lambda f: True, limit=50)
    assert (seam.points, seam.within_limit) == (0, None)


def test_seam_without_points_is_never_within_the_limit(monkeypatch):
    from build123d import Box, Pos

    from ves.cad import fit_kernel

    monkeypatch.setattr(fit_kernel, "_seam_grid", lambda faces: ([], 0.0))
    seam = seam_of(Pos(0, 0, 10) * Box(10, 10, 10), Box(10, 10, 10), lambda f: True, limit=5)
    assert seam.within_limit is None
    assert seam.largest_mm is None
    assert "nothing was measured" in seam.reason


def test_seam_of_stored_parts(parts):
    small, large = parts / "small", parts / "large"
    below = {"minimum_mm": (-5, -5, 0), "maximum_mm": (5, 5, 10), "facing": (0, 0, -1)}

    def run(place, limit=None, **changes):
        faces = {**below, "expected_count": 1, **changes}
        seam = Seam(faces_b=faces, limit_mm=limit)
        return measure_fit(large, small, placement_b=place, seam=seam).result

    on_top = run(moved(0, 0, 20), 0.01)
    assert (on_top.state, on_top.seam.within_limit) == ("touching", True)
    assert on_top.seam.largest_mm == pytest.approx(0, abs=1e-6)
    above = run(moved(0, 0, 20.5), 0.01)
    assert above.seam.within_limit is False
    assert above.seam.smallest_mm == pytest.approx(0.5, abs=1e-6)
    assert run(moved(0, 0, 20.5)).seam.within_limit is None
    # The chosen face lies 0.001 mm inside the other part.
    sunk = run(moved(0, 0, 19.999), 0.01)
    assert sunk.seam.largest_mm < 0.01
    assert (sunk.state, sunk.seam.within_limit) == ("overlapping", False)
    with pytest.raises(CadError) as caught:
        run(moved(0, 0, 20), expected_count=2)
    assert caught.value.code == "face_selection"
    assert measure_fit(small, large, placement_b=moved(50, 0, 0)).result.seam is None


def door_pair(gap=3.0, corner=40.0, lift=0.0, shift=0.0, wave=0.0, rounds=0.0, sheet=False):
    """A door 300 x 200 mm in an opening of a curved skin with a radius of 1500 mm."""
    from build123d import (
        Axis,
        Cylinder,
        Face,
        Plane,
        Pos,
        Rectangle,
        RectangleRounded,
        Rot,
        Spline,
        Wire,
        extrude,
    )

    def outline(offset):
        width, height = 300 + 2 * offset, 200 + 2 * offset
        if wave and not offset:
            points = []
            for i in range(480):
                angle = 2 * math.pi * i / 480
                far = wave * math.sin(48 * angle)
                points.append(((150 + far) * math.cos(angle), (100 + far) * math.sin(angle), 0))
            return Face(Wire([Spline(*points, periodic=True)]))
        if wave:
            points = [
                ((150 + offset) * math.cos(a), (100 + offset) * math.sin(a), 0)
                for a in (2 * math.pi * i / 480 for i in range(480))
            ]
            return Face(Wire([Spline(*points, periodic=True)]))
        if not corner:
            return Rectangle(width, height)
        return RectangleRounded(width, height, corner + offset)

    skin = Pos(0, 0, -1500) * Rot(90, 0, 0) * (Cylinder(1500, 600) - Cylinder(1460, 600))
    tool = Plane.XY.offset(-200)
    opening = skin - Pos(shift, 0, 0) * extrude(tool * outline(gap), 400)
    opening = opening & extrude(tool * Rectangle(500, 400), 400)
    door = Pos(0, 0, lift) * (skin & extrude(tool * outline(0), 400))
    parts = [part.solids().sort_by(Axis.Z)[-1] for part in (opening, door)]
    result = []
    for part in parts:
        top = max(part.faces(), key=lambda f: (f.normal_at().Z > 0.9, f.center().Z))
        if rounds:
            wire = top.outer_wire() if part is parts[1] else top.inner_wires()[0]
            part = part.fillet(rounds, wire.edges()).solid()
        if sheet:
            part = (part - Pos(0, 0, -1) * part).solids().sort_by(Axis.Z)[-1]
        result.append(part)
    return result


def line_of(first, second, overlap=None, **rule) -> LineMeasurement:
    from ves.cad.fit_kernel import measure_line

    everywhere = {"minimum_mm": (-1e3,) * 3, "maximum_mm": (1e3,) * 3, "expected_count": 1}
    limits = {"gap_mm": 3, "gap_tolerance_mm": 0.5, "flush_tolerance_mm": 0.5}
    line = SeamLine(**{"faces_b": everywhere, "depth_mm": 5, **limits, **rule})
    skin = [max(second.faces(), key=lambda f: (f.normal_at().Z > 0.9, f.center().Z))]
    overlap = overlap or {"overlap_mm3": 0, "overlap_bounds": None}
    found = measure_line(skin, [first], [second], line, overlap)
    return LineMeasurement.model_validate(found)


def kinds(line) -> set:
    return {fault.kind for fault in line.faults}


@pytest.mark.parametrize(
    "pair, rule",
    [
        ({}, {}),
        ({"corner": 0}, {"corners": 4}),
        ({"corner": 1}, {}),
        ({"rounds": 2}, {}),
        ({"sheet": True}, {"depth_mm": 0.5}),
    ],
    ids=["rounded corners", "sharp corners", "tight corners", "round edges", "sheet of 1 mm"],
)
def test_line_of_a_good_door_has_no_faults(pair, rule):
    line = line_of(*door_pair(**pair), **rule)
    assert line.faults == []
    assert line.gap_smallest.value == pytest.approx(3, abs=0.01)
    assert line.gap_largest.value == pytest.approx(3, abs=0.1 if pair.get("corner") == 1 else 0.01)
    assert line.flush_lowest.value == pytest.approx(0, abs=0.02)
    assert line.flush_highest.value == pytest.approx(0, abs=0.02)
    assert line.spacing_mm <= 2


def test_line_of_parts_that_touch_or_cross():
    from ves.cad.fit_kernel import measure_solids

    for shift, wrong in ((3, set()), (3.5, {"overlap", "no_neighbour"})):
        opening, door = door_pair(shift=shift)
        line = line_of(opening, door, measure_solids([opening], [door]))
        assert kinds(line) == {"gap_too_small", "gap_too_large"} | wrong
        assert line.gap_smallest.value == pytest.approx(0, abs=0.01)


def test_line_names_what_is_wrong_and_where():
    shifted = line_of(*door_pair(shift=0.8))
    assert kinds(shifted) == {"gap_too_small", "gap_too_large"}
    assert shifted.gap_smallest.value == pytest.approx(2.2, abs=0.01)
    assert shifted.gap_largest.value == pytest.approx(3.8, abs=0.01)
    assert shifted.gap_smallest.at_mm[0] == pytest.approx(-150, abs=0.5)
    # The opening lies lower than a door that is too far out.
    lifted = line_of(*door_pair(lift=0.8))
    assert kinds(lifted) == {"not_flush"}
    assert lifted.flush_lowest.value == pytest.approx(-0.8, abs=0.03)
    # Without limits the same line is only measured.
    free = line_of(
        *door_pair(lift=0.8), gap_mm=None, gap_tolerance_mm=None, flush_tolerance_mm=None
    )
    assert free.faults == []
    corners = line_of(*door_pair(corner=0))
    assert [(f.kind, f.value, f.limit) for f in corners.faults] == [("corners", 4, 0)]


def test_line_with_waves_is_not_smooth():
    even = line_of(*door_pair(wave=1e-6), step_mm=20)
    assert even.faults == []
    wavy = line_of(*door_pair(wave=0.2), step_mm=20)
    assert "dent" in kinds(wavy)
    assert 0.1 < wavy.deepest_dent.value < 0.4


def leaning_door(lean, bow=0.0, dent=0.0, rounds=0.0):
    """A door cut along one direction out of a crowned skin that leans away from it.

    Its long upper edge is straight, bulges by `bow`, or has a dent of 60 mm in the middle.
    """
    from build123d import Axis, Cylinder, Face, Line, Plane, Pos, Rot, Spline, Wire, extrude
    from build123d import ThreePointArc as Arc

    cut = Plane.XY.rotated((lean, 0, 0))

    def outline(off):
        def high(x):
            inward = dent * math.cos(math.pi * x / 60) ** 2 if abs(x) < 30 else 0
            return 100 + off + bow * (1 - (x / 110) ** 2) - inward

        w, r = 150 + off, 40 + off
        upper = [(x, high(x)) for x in range(110, -111, -2)]
        upper = Spline(*upper) if bow or dent else Line(upper[0], upper[-1])

        def corner(x, y, one, other):
            middle = (x * (110 + r * math.sqrt(0.5)), y * (60 + r * math.sqrt(0.5)))
            return Arc(one, middle, other)

        h = 100 + off
        edges = [
            Line((-110, -h), (110, -h)),
            corner(1, -1, (110, -h), (w, -60)),
            Line((w, -60), (w, 60)),
            corner(1, 1, (w, 60), (110, h)),
            upper,
            corner(-1, 1, (-110, h), (-w, 60)),
            Line((-w, 60), (-w, -60)),
            corner(-1, -1, (-w, -60), (-110, -h)),
        ]
        return extrude(cut.offset(-200) * Face(Wire(edges)), 400)

    skin = Pos(0, 0, -1500) * Rot(90, 0, 0) * (Cylinder(1500, 900) - Cylinder(1460, 900))
    parts = [part.solids().sort_by(Axis.Z)[-1] for part in (skin - outline(3), skin & outline(0))]
    if rounds:
        top = max(parts[1].faces(), key=lambda f: (f.normal_at().Z > 0.8, f.center().Z))
        parts[1] = parts[1].fillet(rounds, top.outer_wire().edges()).solid()
    return parts


@pytest.mark.parametrize("lean", [0, 20, -35])
def test_line_cut_straight_through_a_leaning_skin_has_no_dent(lean):
    """In the skin itself such an edge is bent by up to 2.7 mm, which used to count as a dent."""
    for shape in ({}, {"bow": 1.5}, {"rounds": 2}):
        line = line_of(*leaning_door(lean, **shape), step_mm=20)
        assert "dent" not in kinds(line)
        assert line.deepest_dent is None or line.deepest_dent.value < 0.01


@pytest.mark.parametrize("lean", [0, 20, -35])
def test_a_round_neither_hides_nor_adds_a_kink(lean):
    """The bulging edge meets its corners at 1.56 degrees, on a leaning skin at a bit more."""
    sharp, rounded = (
        line_of(*leaning_door(lean, bow=1.5, rounds=size), step_mm=20) for size in (0, 2)
    )
    assert sharp.sharpest_kink.value > 1.5
    assert rounded.sharpest_kink.value == pytest.approx(sharp.sharpest_kink.value, abs=0.2)
    assert line_of(*leaning_door(lean, rounds=2), step_mm=20).sharpest_kink.value < 0.2


@pytest.mark.parametrize("length, deep, high", [(8, 0.2, 1), (18, 1, 4.5), (190, 1, 3)])
def test_a_flaw_in_the_edge_alone_is_found(length, deep, high):
    """A scoop that ends above depth_mm: the wall is straight there, but everybody sees the edge."""
    from build123d import Box, Cylinder, Pos

    radius = (length**2 / 4 + deep**2) / 2 / deep
    door = Box(300, 300, 15) - Pos(0, 150 - deep + radius, 7.5) * Cylinder(radius, 2 * high)
    body = (Box(700, 700, 15) - Box(306, 306, 30)).solid()
    line = line_of(body, door.solid(), corners=4)
    assert kinds(line) & {"dent", "corners"}
    if "dent" in kinds(line):
        assert 0.75 * deep < line.deepest_dent.value < 1.01 * deep


@pytest.mark.parametrize("bend, slant, rounds", [(25, 25, 2), (25, 40, 5), (4, 37, 3)])
def test_a_slanted_crease_across_the_gap_is_no_flaw(bend, slant, rounds):
    """The round has a step in its border there, and straight across the skin leans otherwise."""
    from build123d import Plane, Polyline, Pos, RectangleRounded, Rot, extrude, make_face

    from ves.cad.fit_kernel import measure_line

    low = 500 * math.tan(math.radians(bend / 2))
    roof = [(-500, -low), (0, 0), (500, -low), (500, -low - 15), (0, -15), (-500, -low - 15)]
    skin = extrude(Plane.XZ * make_face(Polyline(*roof, close=True)), 500, both=True)
    skin = Rot(0, 0, slant) * skin
    body, cut = (
        extrude(RectangleRounded(300 + 2 * off, 200 + 2 * off, 40 + off), 300, both=True)
        for off in (3, 0)
    )
    body, door = max((skin - body).solids(), key=lambda part: part.volume), (skin & cut).solid()

    def top(part):
        faces = [face for face in part.faces() if face.normal_at().Z > 0.9 and face.area > 1000]
        return sorted(faces, key=lambda face: face.center().Z)[-2:]

    edges = [edge for face in top(door) for edge in face.edges()]
    edges = [edge for edge in edges if sum(edge.is_same(other) for other in edges) == 1]
    door = door.fillet(rounds, edges).solid()
    faces = {"minimum_mm": (-1e3,) * 3, "maximum_mm": (1e3,) * 3, "expected_count": 2}
    rule = SeamLine(
        faces_b=faces, depth_mm=10, gap_mm=3, gap_tolerance_mm=0.5, flush_tolerance_mm=0.5
    )
    none = {"overlap_mm3": 0, "overlap_bounds": None}
    assert measure_line(top(door), [body], [door], rule, none)["faults"] == []
    lower = Pos(0, 0, -1) * door
    found = measure_line(top(lower), [body], [lower], rule, none)
    assert [fault["kind"] for fault in found["faults"]] == ["not_flush"]
    assert found["flush_lowest"]["value"] == pytest.approx(
        math.cos(math.radians(bend / 2)), abs=0.01
    )
    assert found["flush_highest"]["value"] == pytest.approx(
        math.cos(math.radians(bend / 2)), abs=0.01
    )


def test_a_wall_with_a_draft_under_a_leaning_skin_has_no_dent():
    from build123d import Box, Pos, RectangleRounded, Rot, extrude

    def tool(off):
        shape = RectangleRounded(300 + 2 * off, 200 + 2 * off, 40 + off)
        return Rot(20, 0, 0) * Pos(0, 0, -250) * extrude(shape, 500, taper=-5)

    plate = Box(900, 900, 15)
    door = (plate & tool(0)).solid()
    top = max(door.faces(), key=lambda face: (face.normal_at().Z > 0.9, face.center().Z))
    door = door.fillet(5, top.outer_wire().edges()).solid()
    assert line_of((plate - tool(3)).solid(), door, depth_mm=10).faults == []


@pytest.mark.parametrize("deep, seen", [(0, 0), (0.2, 0.124), (0.5, 0.434), (1, 0.8)])
def test_a_flaw_inside_a_round_is_found(deep, seen):
    """It changes neither the border of the skin nor the wall further down."""
    from build123d import Axis, Box, Cylinder, Pos

    door = Box(300, 300, 15)
    door = door.fillet(2, door.faces().sort_by(Axis.Z)[-1].edges()).solid()
    if deep:
        door = (door - Pos(0, 150 - deep + 40, 7.5) * Cylinder(40, 4)).solid()
    body = (Box(700, 700, 15) - Box(306, 306, 30)).solid()
    faults = line_of(body, door, corners=4).faults
    assert [fault.kind for fault in faults] == (["uneven_round"] if deep else [])
    if deep:
        assert faults[0].value == pytest.approx(seen, abs=0.05)
        assert abs(faults[0].at_mm[0]) < 15 and faults[0].at_mm[1] > 145


@pytest.mark.parametrize("edges", [1, 3])
def test_a_flaw_is_found_where_only_some_edges_have_a_round(edges):
    """With one round edge of four the usual radius is 0, but that edge is still looked at."""
    from build123d import Axis, Box, Cylinder, Pos

    door = Box(300, 300, 15)
    top = door.faces().sort_by(Axis.Z)[-1].edges().sort_by(Axis.Y)
    door = door.fillet(2, top[-edges:]).solid()
    body = (Box(700, 700, 15) - Box(306, 306, 30)).solid()
    line = line_of(body, door, corners=4)
    assert line.faults == []
    # Where the line has a round for the most part, its sharp edge is named as not read.
    assert line.round_unread_mm == pytest.approx(296 if edges == 3 else 0, abs=3)
    scooped = (door - Pos(0, 150 - 1 + 40, 7.5) * Cylinder(40, 4)).solid()
    faults = line_of(body, scooped, corners=4).faults
    assert [fault.kind for fault in faults] == ["uneven_round"]
    assert faults[0].value == pytest.approx(0.8, abs=0.05)


def test_rounds_of_two_sizes_are_both_even():
    from build123d import Axis, Box

    door = Box(300, 300, 15)
    edges = door.faces().sort_by(Axis.Z)[-1].edges().sort_by(Axis.Y)
    door = door.fillet(4, [edges[-1]]).solid()
    edges = door.faces().sort_by(Axis.Z)[-1].edges().sort_by(Axis.Y)
    door = door.fillet(2, [edges[0]]).solid()
    body = (Box(700, 700, 15) - Box(306, 306, 30)).solid()
    assert "uneven_round" not in kinds(line_of(body, door, corners=4))


def pair_with_a_crease(
    bend, angle, rounds=0.0, low=0.0, pad=None, depth=5, change=None, curve=None, notch=None
):
    """Door and body from one skin; its crease meets the long edge at (0, 100) at this angle.

    pad: from x to x at that edge the body stands 1.5 mm higher. change: for a flaw in the door.
    curve: the radius of the skin along the crease, which is straight without it.
    notch: from x to x the body ends 12 mm further back, above a floor 23 mm below the skin.
    """
    from build123d import (
        Axis,
        Box,
        Compound,
        Plane,
        Polyline,
        Pos,
        RectangleRounded,
        Rot,
        extrude,
        make_face,
        revolve,
    )

    from ves.cad import fit_kernel

    side, fall = 700, 700 * math.tan(math.radians(bend / 2))
    top = [(-side, -fall), (0, 0), (side, -fall)]
    section = make_face(Polyline(*top, *((x, z - 15) for x, z in reversed(top)), close=True))
    section = Plane.XZ * section
    if curve:
        skin = revolve(section, Axis((0, 0, -curve), (1, 0, 0)))
    else:
        skin = extrude(section, side, both=True)
    skin = Pos(0, 100, 0) * Rot(0, 0, angle - 90) * skin

    def cut(more):
        outline = RectangleRounded(300 + 2 * more, 200 + 2 * more, 40 + more)
        return extrude(outline, 300, both=True)

    def skins(solid):
        return [f for f in solid.faces() if f.normal_at().Z > 0.8 and f.area > 500]

    body = max((skin - cut(3)).solids(), key=lambda solid: solid.volume)
    if pad:
        block = Pos(sum(pad) / 2, 120, 0) * Box(pad[1] - pad[0], 40, 400)
        body = (body + ((Pos(0, 0, 1.5) * skin & block) - cut(3))).solid()
    if notch:
        middle, wide = sum(notch) / 2, notch[1] - notch[0]
        body = (body - Pos(middle, 109, 0) * Box(wide, 12, 400)).solid()
        body = Compound([body, Pos(middle, 109, -23) * Box(wide + 40, 40, 1)])
    door = (skin & cut(0)).solid()
    if rounds:
        edges = [edge for face in skins(door) for edge in face.edges()]
        edges = [e for e in edges if sum(e.is_same(other) for other in edges) == 1]
        door = door.fillet(rounds, edges).solid()
    door = Pos(0, 0, -low) * (change(door) if change else door)
    faces = sorted(skins(door), key=lambda face: -face.area)[:2]
    everything = {"minimum_mm": (-1e3,) * 3, "maximum_mm": (1e3,) * 3, "expected_count": 2}
    limits = {"gap_mm": 3, "gap_tolerance_mm": 0.5, "flush_tolerance_mm": 0.5}
    rule = SeamLine(faces_b=everything, depth_mm=depth, **limits)
    none = {"overlap_mm3": 0, "overlap_bounds": None}
    return fit_kernel._read_line(faces, body.solids(), [door], rule, none)


@pytest.mark.parametrize(
    "bend, angle, rounds",
    [(4, 8, 2), (12, 15, 0), (25, 8, 0), (25, 20, 2), (12, 25, 2), (25, 60, 2), (12, 90, 2)],
)
def test_a_crease_at_any_angle_to_the_gap_is_no_flaw(bend, angle, rounds):
    line = pair_with_a_crease(bend, angle, rounds)["line"]
    assert line["faults"] == []
    assert line["flush_lowest"]["value"] == pytest.approx(0, abs=0.01)
    assert line["flush_highest"]["value"] == pytest.approx(0, abs=0.01)


@pytest.mark.parametrize(
    "bend, angle, depth", [(4, 8, 5), (12, 15, 5), (12, 8, 0.4), (25, 15, 0.4)]
)
def test_a_slanted_crease_on_a_curved_skin_is_no_slope(bend, angle, depth):
    """The way over the gap follows the crease, so it is up to 8 mm long for 1 mm over the gap."""
    read = pair_with_a_crease(bend, angle, depth=depth, curve=1200)
    places = [one for one in read["places"] if one["fault"] is None]
    assert len(places) > 460
    assert max(abs(one["slope_degrees"]) for one in places) < 0.5  # up to 7 degrees before
    assert max(abs(one["flush_mm"]) for one in places) < 0.05


@pytest.mark.parametrize("bend, angle, depth", [(4, 8, 5), (12, 20, 5), (4, 8, 0.4)])
def test_what_lies_in_a_wider_gap_is_not_taken_for_the_skin(bend, angle, depth):
    """A slanted way can end in a stretch where the gap is wider, above the frame or a floor."""
    read = pair_with_a_crease(bend, angle, depth=depth, notch=(10, 60))
    kinds = {fault["kind"]: fault for fault in read["line"]["faults"]}
    assert kinds["no_skin"]["count"] < 20
    assert "not_flush" not in kinds  # 22 mm before
    assert {place["fault"] for place in read["places"]} <= {None, "no_skin", "no_neighbour"}


@pytest.mark.parametrize("angle, pad", [(35, (-29, -10)), (45, (-29, -16)), (60, (-29, -22))])
def test_a_step_of_the_body_beside_a_crease_is_found(angle, pad):
    """Every stretch of the body near the crease is compared, from some place of the door."""
    line = pair_with_a_crease(4, angle, pad=pad, depth=10)["line"]
    assert [fault["kind"] for fault in line["faults"]] == ["not_flush"]
    assert line["flush_highest"]["value"] == pytest.approx(1.5, abs=0.02)


def pair_with_a_crease_along_the_gap(inside, bend, radius=0.0, on="door", low=0.0, turned=0.0):
    """A flat door and body; one skin bends away from this far inside its edge on.

    low: the whole door lies lower. turned: the body's skin rises by so many degrees from its edge.
    """
    from build123d import Axis, Box, Line, Plane, Pos, ThreePointArc, extrude, make_face

    from ves.cad import fit_kernel

    turn = math.radians(bend)
    begin = 100 - inside if on == "door" else 103 + inside
    way = -1 if on == "door" else 1

    def round_at(angle):
        return begin + way * radius * math.sin(angle), -radius * (1 - math.cos(angle))

    end = round_at(turn) if radius else (begin, 0)
    last = (way * 300, end[1] - abs(way * 300 - end[0]) * math.tan(turn))
    skin = [Line(end, last), Line((-way * 300, 0), (begin, 0))]
    if radius:
        skin.append(ThreePointArc((begin, 0), round_at(turn / 2), end))
    below = [(last[0], -200), (-way * 300, -200)]
    skin += [Line(last, below[0]), Line(*below), Line(below[1], (-way * 300, 0))]
    plate = extrude(Plane.YZ * make_face(skin), 150, both=True)
    door = Pos(0, 0, -low) * (plate & Pos(0, 50, 0) * Box(200, 100, 600)).solid()
    # The body stands beside this one edge only.
    body = (plate & Pos(0, 153, 0) * Box(300, 100, 600)).solid()
    body = body.rotate(Axis((0, 103, 0), (1, 0, 0)), turned)
    top = [face for face in door.faces() if face.normal_at().Z > 0.8]
    skins = {"minimum_mm": (-1e3,) * 3, "maximum_mm": (1e3,) * 3, "expected_count": len(top)}
    rule = SeamLine(faces_b=skins, depth_mm=5, corners=4)
    none = {"overlap_mm3": 0, "overlap_bounds": None}
    read = fit_kernel._read_line(top, [body], [door], rule, none)["places"]
    return [one for one in read if abs(one["at_mm"][0]) < 95 and one["at_mm"][1] > 99.9]


@pytest.mark.parametrize(
    "inside, bend, radius",
    [(1, 20, 0), (3, 20, 0), (5, 30, 0), (3, -20, 0), (5, 20, 10), (7, 20, 0)],
)
@pytest.mark.parametrize("on", ["door", "body"])
def test_a_crease_along_the_gap_is_no_step(inside, bend, radius, on):
    """The skin was carried on over the gap from beyond the crease: up to 4.4 mm out of flush."""
    for low in (0, 0.8):
        read = pair_with_a_crease_along_the_gap(inside, bend, radius, on, low)
        if inside <= 2:
            # So narrow a strip can as well be a flaw of the edge.
            assert {one["fault"] for one in read if abs(one["at_mm"][0]) < 75} == {"no_skin"}
            continue
        assert len(read) > 50 and not any(one["fault"] for one in read)
        for one in read:
            assert one["flush_mm"] == pytest.approx(low, abs=0.02)
            assert one["slope_degrees"] == pytest.approx(0, abs=0.2)


def test_a_slope_over_the_gap_beside_a_crease_is_still_read():
    for one in pair_with_a_crease_along_the_gap(3, 20, turned=4):
        assert one["slope_degrees"] == pytest.approx(4, abs=0.1)


def test_the_way_over_the_gap_stays_between_two_creases():
    from types import SimpleNamespace

    from build123d import Vector

    from ves.cad.fit_kernel import _Line

    def turn(x, *creases):
        """creases: where each meets the line, and how far it goes aside for each mm outward."""
        line = SimpleNamespace(
            creases=[(Vector(at, 0, 0), Vector(way, 1, 0)) for at, way in creases]
        )
        way = _Line.across(line, Vector(x, 0, 0), Vector(0, 0, 1), Vector(0, 1, 0), 10)
        return way and way.X

    assert turn(0) == 0
    assert turn(5, (0, 0)) == 0
    assert turn(0, (0, 1)) == pytest.approx(1)
    assert turn(6, (0, 1)) == pytest.approx(0.5)  # 12 mm out the crease is 6 mm away
    assert turn(-6, (0, 1)) == pytest.approx(0.5)  # 12 mm behind the line too
    assert turn(13, (0, 1)) == 0
    # Between two creases it keeps clear of both; where they meet within the gap it cannot.
    assert 0 < turn(6, (0, 1), (24, 1)) <= 1
    assert turn(2, (0, 1), (4, -1)) is None

    # No stretch of either part is left out: places 2 mm apart are compared less than 6 mm apart.
    for creases in ([(0, 6)], [(0, 1)], [(-10, -1), (12, 0.6)], [(-10, 0.5), (3, 1.2)]):
        turns = [turn(x, *creases) for x in range(-150, 151, 2)]
        for way in (-10, 10):
            met = [x + way * aside for x, aside in zip(range(-150, 151, 2), turns, strict=True)]
            assert max(after - before for before, after in itertools.pairwise(met)) < 6
            assert min(after - before for before, after in itertools.pairwise(met)) > 0


@pytest.mark.parametrize("lean, radius", [(30, 0.5), (35, 2), (45, 2)])
def test_a_round_in_the_corner_of_a_leaning_cut_is_even(lean, radius):
    from build123d import Axis, Box, Cylinder, Pos, RectangleRounded, Rot, extrude

    def cut(more):
        outline = RectangleRounded(300 + 2 * more, 200 + 2 * more, 40 + more)
        return Rot(lean, 0, 0) * extrude(outline, 600, both=True)

    skin = Box(900, 900, 25)
    body = max((skin - cut(3)).solids(), key=lambda solid: solid.volume)
    door = (skin & cut(0)).solid()
    top = door.faces().sort_by(Axis.Z)[-1]
    edge = top.bounding_box().max.Y
    door = door.fillet(radius, top.edges()).solid()
    assert "uneven_round" not in kinds(line_of(body, door, depth_mm=8))
    if radius == 2:
        tool = Rot(lean, 0, 0) * Pos(0, 40 - 0.8, 0) * Cylinder(40, 6)
        scooped = (door - Pos(0, edge, 12.5) * tool).solid()
        assert "uneven_round" in kinds(line_of(body, scooped, depth_mm=8))


@pytest.mark.parametrize(
    "bend, angle, rounds", [(12, 90, 2), (12, 25, 2), (25, 70, 2), (35, 33, 3), (-25, 45, 2)]
)
def test_a_round_is_read_where_a_crease_crosses_it(bend, angle, rounds):
    read = pair_with_a_crease(bend, angle, rounds, depth=6)
    assert read["line"]["round_mm"] == pytest.approx(rounds, abs=0.01)
    assert read["rounds"] == read["unread_rounds"] == []
    assert read["line"]["round_unread_mm"] == 0


@pytest.mark.parametrize("bend, angle", [(12, 90), (25, 60), (-12, 90)])
@pytest.mark.parametrize("at", [0, 3])
def test_a_flaw_where_a_crease_crosses_a_round_is_never_even(bend, angle, at):
    """It is found, or the place is reported as unread. A wide one is found."""
    from build123d import Cylinder, Pos

    def scoop(radius, deep):
        tool = Pos(at, 100 + radius - deep, 0) * Cylinder(radius, 80)
        return lambda door: max((door - tool).solids(), key=lambda solid: solid.volume)

    wide = pair_with_a_crease(bend, angle, 2, change=scoop(40, 0.4))
    assert max(one["value"] for one in wide["rounds"]) > 0.05
    narrow = pair_with_a_crease(bend, angle, 2, change=scoop(6, 0.2))
    found = [*narrow["rounds"], *narrow["unread_rounds"]]
    assert any(abs(one["at_mm"][0] - at) < 6 and one["at_mm"][1] > 90 for one in found)
    assert {one["reason"] for one in narrow["unread_rounds"]} <= {"crease"}
    LineMeasurement.model_validate(narrow["line"])


def test_an_edge_that_is_sharp_has_no_round_to_read():
    sharp = pair_with_a_crease(12, 90)
    assert sharp["line"]["round_mm"] == sharp["line"]["round_unread_mm"] == 0
    assert sharp["rounds"] == sharp["unread_rounds"] == []


def test_a_scrap_does_not_stand_for_the_outline(monkeypatch):
    from build123d import Pos, Sphere

    from ves.cad import fit_kernel

    # Beside the bump an edge of 0.4 mm is left, whose ends lie as close as other joints.
    aside = 100 - 2 + math.sqrt(0.5) * (2 + 0.4 - 3)
    bump, outline = Pos(1, aside, aside - 100) * Sphere(3), fit_kernel._outline
    for order in (1, -1):
        monkeypatch.setattr(fit_kernel, "_outline", lambda faces, o=order: outline(faces[::o]))
        read = pair_with_a_crease(25, 60, 2, change=lambda door: (door + bump).solid())
        assert read["line"]["length_mm"] == pytest.approx(937, abs=2)
        assert read["line"]["faults"]
        assert read["outline"]["share"] == pytest.approx(1, abs=1e-3)


def test_the_share_of_the_outline_that_was_read():
    from types import SimpleNamespace

    from build123d import Box, Circle, Cylinder, Line, Pos

    from ves.cad.fit_kernel import _outline

    def top(solid):
        return max(solid.faces(), key=lambda face: face.center().Z)

    plate = top((Box(100, 100, 10) - Cylinder(5, 20)).solid())
    assert _outline([plate])[2] == []  # An opening is no part of the outline.
    loop, _, missing = _outline([plate, top(Pos(200, 0, 0) * Box(50, 50, 10))])
    assert sum(edge.length for edge, *_ in loop) == pytest.approx(400)
    assert sum(edge.length for edge in missing) == pytest.approx(200)
    # Most of this one is open, and a scrap is closed.
    lines = [Line((0, 0), (100, 0)), Line((100, 0), (100, 50)), *Circle(2).edges()]
    with pytest.raises(CadError, match="150 mm of 163 mm stay open"):
        _outline([SimpleNamespace(edges=lambda: lines)])


def test_a_skin_in_two_pieces_is_not_measured_in_full():
    """Only the longer outline is read. The other one must not pass as good."""
    from build123d import Axis, Box

    from ves.cad.fit_kernel import read_line

    whole = Box(300, 200, 20)
    door = (whole.fillet(2, whole.faces().sort_by(Axis.Z)[-1].edges()) - Box(4, 300, 60)).solids()
    body = (Box(600, 500, 20) - Box(306, 206, 60)).solid()
    skin = {"minimum_mm": (-200,) * 3, "maximum_mm": (200,) * 3, "facing": (0, 0, 1)}
    skin["within_degrees"] = 30
    limits = {"gap_mm": 3, "gap_tolerance_mm": 0.5, "corners": 4}
    rule = SeamLine(faces_b={**skin, "expected_count": 2}, depth_mm=5, **limits)
    read = read_line([body], list(door), rule)
    assert read["outline"]["share"] == pytest.approx(0.5, abs=0.01)
    unseen = [one for one in read["places"] if one["fault"] == "no_skin" and one["gap_mm"] is None]
    assert sum(one["length_mm"] for one in unseen) == pytest.approx(read["line"]["length_mm"])
    fault = next(one for one in read["line"]["faults"] if one["kind"] == "no_skin")
    assert fault["count"] == len(unseen) < read["line"]["points"] == len(read["places"])
    assert read["line"]["round_unread_mm"] >= read["line"]["length_mm"] * 0.99
    LineMeasurement.model_validate(read["line"])


def test_a_round_without_a_wall_or_missing_for_a_stretch_is_unread():
    from ves.cad.fit_kernel import _unread

    places = [(i, 0, 0) for i in range(8)]
    reasons = ["sharp", "", "", "no_wall", "no_wall", "no_wall", "", "sharp"]
    found = _unread(reasons, [2.0] * 8, places)
    assert [(one["reason"], one["points"], one["length_mm"]) for one in found] == [
        ("no_wall", 3, 6),
        ("sharp", 2, 4),
    ]
    assert found[0]["at_mm"] == (4, 0, 0)
    assert _unread([""] * 8, [2.0] * 8, places) == []
    assert _unread(["unclear"] * 8, [2.0] * 8, places)[0]["length_mm"] == 16


@pytest.mark.parametrize("angle", [8, 20, 60])
def test_a_low_door_with_a_slanted_crease_is_not_flush(angle):
    line = pair_with_a_crease(12, angle, low=0.8)["line"]
    assert [fault["kind"] for fault in line["faults"]] == ["not_flush"]
    assert abs(line["flush_highest"]["value"]) == pytest.approx(0.8, abs=0.02)


def test_a_kink_with_a_tight_curve_back_keeps_its_size():
    from build123d import Face, Line, Pos, ThreePointArc, Wire, extrude

    turn, radius = math.radians(6), 20

    def shape(off):
        def back(angle):
            aside = math.sin(turn) - math.sin(angle)
            return 20 - radius * aside, 100 + off - radius * (math.cos(angle) - math.cos(turn))

        w = 100 + off
        corners = [back(0), (-w, back(0)[1]), (-w, -w), (w, -w), (w, w), back(turn)]
        edges = [Line(*ends) for ends in zip(corners, corners[1:], strict=False)]
        edges.append(ThreePointArc(back(turn), back(turn / 2), back(0)))
        return Pos(0, 0, -20) * extrude(Face(Wire(edges)), 40)

    from build123d import Box

    plate = Box(400, 400, 15)
    line = line_of((plate - shape(3)).solid(), (plate & shape(0)).solid(), corners=4)
    assert "kink" in kinds(line)
    assert line.sharpest_kink.value == pytest.approx(6, abs=0.01)


@pytest.mark.parametrize("lean", [0, 20, -35])
def test_dent_in_a_line_is_found_however_the_skin_leans(lean):
    line = line_of(*leaning_door(lean, dent=0.2), step_mm=20)
    assert "dent" in kinds(line)
    # Seen from the skin. The hollow part of the dent is about half as deep as the whole.
    assert 0.1 < line.deepest_dent.value < 0.15
    assert abs(line.deepest_dent.at_mm[0]) < 5
    small = line_of(*leaning_door(lean, dent=0.04), step_mm=20)
    assert "dent" not in kinds(small) and small.deepest_dent.value > 0.015


def plate_with_upper_line(points):
    """A door 200 mm high with this upper line, and a plate around it with a gap of 3 mm."""
    from build123d import Plane, Polygon, extrude

    def block(*corners):
        flat = Polygon(*corners, align=None)
        return extrude(Plane.XY.offset(-20) * flat, 20, dir=(0, 0, 1))

    (left, first), (right, last) = points[0], points[-1]
    door = block(*points, (right, -200), (left, -200)).solid()
    raised = [(a, b + 3) for a, b in points]
    hole = [(left - 3, first + 3), *raised, (right + 3, last + 3)]
    hole += [(right + 3, -203), (left - 3, -203)]
    plate = (block((-500, -500), (500, -500), (500, 500), (-500, 500)) - block(*hole)).solid()
    return plate, door


def pieces(at, ways, length):
    points = [at]
    for way in ways:
        x, y = points[-1]
        points.append(
            (x + length * math.cos(math.radians(way)), y + length * math.sin(math.radians(way)))
        )
    return points


def test_a_kink_between_straight_pieces_is_not_a_dent_too():
    plate, door = plate_with_upper_line([(-200, 0), (0, -3), (200, 0)])
    line = line_of(plate, door, corners=4, step_mm=20)
    assert kinds(line) == {"kink"}
    assert line.sharpest_kink.value == pytest.approx(1.719, abs=0.01)
    assert line.deepest_dent is None or line.deepest_dent.value < 1e-6


def test_a_bend_in_straight_pieces_is_one_bend():
    """Traced lines consist of such pieces. A kink of up to 0.5 degrees alone is no fault."""
    # A hollow of 14 pieces of 15 mm between two straight stretches.
    turned = [0.45 * k for k in (-1, -2, -3, -3, -2, -1, 0, 0, 1, 2, 3, 3, 2, 1)]
    hollow = pieces((-105, 0), turned, 15)
    plate, door = plate_with_upper_line([(-250, 0), *hollow, (250, hollow[-1][1])])
    line = line_of(plate, door, corners=4, step_mm=20)
    assert kinds(line) == {"dent"}
    # Down to where the line turns outwards for the last time on both sides.
    inner = [y for _, y in hollow[2:13]]
    assert line.deepest_dent.value == pytest.approx(max(inner) - min(inner), abs=0.1)
    assert abs(line.deepest_dent.at_mm[0]) < 20
    # Seven pieces that turn by 3 degrees each are one rounded bend to the inside.
    arch = pieces((-100, 0), [-9 + 3 * k for k in range(7)], 25)
    line = line_of(*plate_with_upper_line(arch), corners=4, inward_bends=1, step_mm=20)
    assert kinds(line) == {"kink"} and line.inward_bends == 1


@pytest.mark.parametrize("bottom", [40, 95, 110, 130])
def test_a_flat_hollow_is_as_deep_as_its_bottom(bottom):
    """All its kinks have 0.45 degrees. The bottom does not turn, however long it is."""
    side, deep = 40, 80 * math.sin(math.radians(0.45))
    run = bottom / 2
    shape = [(run + 2 * side, 0), (run + side, -deep / 2), (run, -deep / 2 - 0.3)]
    deep = deep / 2 + 0.3
    points = [(-x, y) for x, y in shape] + [(x, y) for x, y in shape[::-1]]
    plate, door = plate_with_upper_line([(-300, 0), *points, (300, 0)])
    line = line_of(plate, door, corners=4, step_mm=20)
    assert "dent" in kinds(line)
    assert line.deepest_dent.value == pytest.approx(deep, abs=0.1)
    # Its two ends turn inwards apart from each other, but it is one dent.
    assert [dent["kind"] for dent in read_all(plate, door)["dents"]] == ["dent"]


@pytest.mark.parametrize("piece, within", [(20, 14), (70, 10), (95, 8)])
def test_how_much_a_bend_turns_within_300_mm_is_told(piece, within):
    """Seven kinks of 2 degrees are one bend, however gentle. The rear edge of a hood is no bend."""
    line = pieces((-4 * piece, 0), [-7 + 2 * k for k in range(8)], piece)
    ends = [(-460, line[0][1]), *line, (460, line[-1][1])]
    (bend,) = [d for d in read_all(*plate_with_upper_line(ends))["dents"] if d["value"] > 0.01]
    assert bend["kind"] == "inward_bend"
    assert bend["turn_degrees"] == pytest.approx(14, abs=0.1)
    assert bend["turn_within_300_degrees"] == pytest.approx(within, abs=0.5)


def test_a_stated_bend_beside_long_straight_sides_is_no_dent():
    bend = [(-200, 60), (-20, 60), (0, 40), (0, 0), (200, 0)]
    line = line_of(*plate_with_upper_line(bend), corners=7, inward_bends=1, step_mm=20)
    assert "dent" not in kinds(line)


def read_all(first, second, step=10, depth=5):
    from ves.cad.fit_kernel import _read_line

    anywhere = {"minimum_mm": (-1e3,) * 3, "maximum_mm": (1e3,) * 3, "expected_count": 1}
    line = SeamLine(faces_b=anywhere, depth_mm=depth, step_mm=step)
    skin = [max(second.faces(), key=lambda f: (f.normal_at().Z > 0.8, f.center().Z))]
    none = {"overlap_mm3": 0, "overlap_bounds": None}
    return _read_line(skin, [first], [second], line, none)


def test_the_gap_at_a_sharp_corner_on_a_leaning_skin_is_not_taken_from_another_side():
    """Straight down from the skin, places near such a corner lie outside of the part."""
    from build123d import Axis, Pos, Rectangle, Sphere, extrude

    def cut(more):
        return extrude(Pos(525, 425) * Rectangle(250 + more, 250 + more), 2000)

    shell = Sphere(1500) - Sphere(1480)
    door = (shell & cut(0)).solids().sort_by(Axis.Z)[-1]
    body = ((shell & cut(300)) - cut(6)).solids().sort_by(Axis.Z)[-1]
    places = read_all(body, door, step=2)["places"]
    gaps = [place["gap_mm"] for place in places if place["gap_mm"] is not None]
    assert len(gaps) > 0.9 * len(places)
    assert gaps == pytest.approx([3] * len(gaps), abs=0.01)


@pytest.mark.parametrize("rounds", [0, 2])
def test_slope_across_a_seam_of_a_crowned_skin_is_zero(rounds):
    places = read_all(*door_pair(rounds=rounds))["places"]
    slopes = [p["slope_degrees"] for p in places if p["fault"] is None]
    assert len(slopes) == len(places)
    assert max(map(abs, slopes)) < 0.1


@pytest.mark.parametrize("turn", [-2, 0.8, 2])
def test_slope_across_a_seam_is_the_angle_between_both_skins(turn):
    """A flat door turned about its middle in a flat plate."""
    from build123d import Plane, Rectangle, Rot, extrude

    def block(width, height):
        return extrude(Plane.XY.offset(-20) * Rectangle(width, height), 20)

    plate, door = (block(500, 400) - block(306, 206)).solid(), block(300, 200).solid()
    places = read_all(plate, Rot(turn, 0, 0) * door)["places"]
    sides = {"upper": [], "lower": [], "ends": []}
    for place in places:
        x, y, _ = place["at_mm"]
        if place["fault"] is None:
            side = "ends" if abs(x) > 149 else "upper" if y > 0 else "lower"
            sides[side].append(place["slope_degrees"])
    assert all(len(found) > 15 for found in sides.values())
    # Turned about x, the door rises by `turn` towards its upper edge, and the plate does not.
    assert sides["upper"] == pytest.approx([-turn] * len(sides["upper"]), abs=0.01)
    assert sides["lower"] == pytest.approx([turn] * len(sides["lower"]), abs=0.01)
    assert sides["ends"] == pytest.approx([0] * len(sides["ends"]), abs=0.01)


def test_the_middle_of_the_gap_and_the_ways_there_can_be_read():
    from build123d import Vector

    body, door = door_pair(rounds=2)
    places = [p for p in read_all(body, door)["places"] if p["fault"] is None]
    assert len(places) > 50
    for place in places[::10]:
        middle, up, out = (Vector(*place[key]) for key in ("middle_mm", "up", "out"))
        assert body.distance_to(middle) == pytest.approx(1.5, abs=0.05)
        assert door.distance_to(middle) == pytest.approx(1.5, abs=0.05)
        assert abs(up.dot(out)) < 1e-6 and up.length == pytest.approx(1) and up.Z > 0.9
        assert (middle - Vector(*place["at_mm"])).dot(out) > 3  # the round and half the gap
        assert body.distance_to(middle + out) < body.distance_to(middle)
    blind = [p for p in read_all(body, door, depth=1)["places"] if p["fault"] == "in_round"]
    assert blind and all(p["middle_mm"] is None and p["up"] and p["out"] for p in blind)


def test_everything_along_a_line_can_be_read():
    from ves.cad import fit_kernel

    points = [(-250, 0), (-100, 0), (-60, -0.3), (-20, 0), (100, 0), (175, -20), (250, 0)]
    plate, door = plate_with_upper_line(points)
    skin = {"minimum_mm": (-300, -300, -0.1), "maximum_mm": (300, 300, 0.1), "expected_count": 1}
    rule = SeamLine(faces_b=skin, depth_mm=5, corners=6, step_mm=10)
    read = fit_kernel.read_line([plate], [door], rule)
    assert read["line"] == fit_kernel.measure_line(
        [f for f in door.faces() if f.center().Z > -0.01],
        [plate],
        [door],
        rule,
        {"overlap_mm3": 0, "overlap_bounds": None},
    )
    places = read["places"]
    assert sum(p["length_mm"] for p in places) == pytest.approx(
        sum(edge.length for edge in door.faces().sort_by()[-1].edges())
    )
    measured = [p for p in places if p["fault"] is None]
    assert len(measured) > 0.9 * len(places)
    assert min(p["gap_mm"] for p in measured) > 2.8 and "flush_mm" in measured[0]
    # Neighbours in the list are neighbours on the line.
    steps = [math.dist(a["at_mm"], b["at_mm"]) for a, b in zip(places, places[1:], strict=False)]
    assert max(steps) < 11
    kinks = [k for k in read["kinks"] if k["value"] > 1e-6]
    assert sum(k["kind"] == "corner" for k in kinks) == 6
    assert sorted(round(k["value"], 2) for k in kinks if k["kind"] == "kink") == [0.43, 0.43, 0.86]
    (bend,) = [d for d in read["dents"] if d["kind"] == "inward_bend"]
    assert bend["turn_degrees"] == pytest.approx(29.9, abs=0.2) and not bend["no_wall"]
    assert bend["at_mm"][0] == pytest.approx(175, abs=3)
    # Below the walls there is nothing to see the bends along.
    deep = fit_kernel.read_line([plate], [door], rule.model_copy(update={"depth_mm": 25}))
    assert {p["fault"] for p in deep["places"]} == {"no_wall"}
    assert deep["dents"] and all(d["no_wall"] for d in deep["dents"])


def test_line_finds_a_narrow_burr():
    from build123d import Box, Pos

    opening, door = door_pair()
    burr = Pos(37, 103, -20) * Box(4, 5, 60) & Pos(0, 0, -30) * Box(400, 400, 50)
    line = line_of((opening + burr).solids()[0], door)
    assert kinds(line) == {"gap_too_small"}
    assert line.gap_smallest.value == pytest.approx(0.5, abs=0.01)
    assert line.gap_smallest.at_mm[0] == pytest.approx(37, abs=2.1)


@pytest.mark.parametrize("depth", [2, 5])
def test_line_between_walls_that_lean(depth):
    from build123d import Box, Cone, Pos

    lean = math.radians(60)
    plate = Pos(0, 0, -10) * Box(500, 500, 20)

    def cone(radius):  # its size at the skin, 5 mm below the top
        return Pos(0, 0, -10) * Cone(radius - 25 * math.tan(lean), radius + 5 * math.tan(lean), 30)

    opening = (plate - cone(150 + 3 / math.cos(lean))).solids()[0]
    door = (plate & cone(150)).solids()[0]
    line = line_of(opening, door, depth_mm=depth)
    assert line.faults == []
    assert line.gap_smallest.value == pytest.approx(3, abs=1e-6)
    assert line.gap_largest.value == pytest.approx(3, abs=1e-6)
    assert line.flush_lowest.value == pytest.approx(0, abs=1e-6)


def test_line_says_where_it_could_not_measure():
    from build123d import Box, Pos

    opening, door = door_pair()
    half = (opening - Pos(-200, 0, 0) * Box(200, 500, 400)).solids()[0]
    missing = line_of(half, door)
    assert "no_neighbour" in kinds(missing)
    assert missing.gap_mean_mm == pytest.approx(3, abs=0.01)
    assert "no_wall" in kinds(line_of(*door_pair(sheet=True), depth_mm=3))
    assert "in_round" in kinds(line_of(*door_pair(rounds=4), depth_mm=2))
    box = {"minimum_mm": (0, 0, 0), "maximum_mm": (2, 2, 2)}
    crossing = line_of(opening, door, {"overlap_mm3": 1.5, "overlap_bounds": box})
    assert crossing.faults[0].kind == "overlap"
    assert crossing.faults[0].at_mm == (1, 1, 1)


def test_line_needs_a_complete_rule_and_few_enough_places():
    opening, door = door_pair()
    with pytest.raises(ValueError, match="belong together"):
        line_of(opening, door, gap_tolerance_mm=None)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("ves.cad.fit_kernel.LINE_POINTS", 10)
        with pytest.raises(CadError, match="step_mm") as caught:
            line_of(opening, door)
    assert caught.value.code == "too_complex"


def test_line_of_stored_parts(parts):
    """Two cubes beside each other: only one side has a neighbour."""
    top = {"minimum_mm": (-5, -5, 9), "maximum_mm": (5, 5, 11), "expected_count": 1}
    line = SeamLine(faces_b={**top, "facing": (0, 0, 1)}, depth_mm=2, step_mm=2, corners=4)
    found = measure_fit(parts / "small", parts / "small", placement_b=moved(13, 0, 0), line=line)
    assert found.result.line.gap_smallest.value == pytest.approx(3, abs=1e-6)
    assert found.result.line.length_mm == pytest.approx(40)
    assert kinds(found.result.line) == {"no_neighbour"}


@pytest.mark.parametrize(("width", "least"), [(4, 0.54), (16, 1.0)])
def test_a_spike_into_the_gap_is_found_though_its_sides_are_steep(width, least):
    from build123d import Box, Polyline, Pos, extrude, make_face

    half = width / 2
    spike = Polyline((2, -half - 1), (-2, -half * 0.3), (-2, half * 0.3), (2, half + 1), close=True)
    frame = Box(400, 400, 20) - Box(206, 206, 30)
    body = frame + Pos(103, 20, 0) * extrude(make_face(spike), 10, both=True)
    line = line_of(body.solids()[0], Box(200, 200, 20).solids()[0], corners=4)
    assert kinds(line) == {"gap_too_small"}
    assert line.gap_smallest.value == pytest.approx(least, abs=0.05)


def creased_pair(dent=0.0):
    """Recipes of a body and its door on a round skin, with one sharp crease across both."""
    middle, turned = 600, (0.5, 0.5, 0.5, 0.5)

    def skin(thick):
        def at(radius, z):
            share = (z - middle) / 900
            return [radius * math.sqrt(1 - share**2), middle + radius * share]

        inner = 900 - thick
        lines = [
            {"kind": "arc", "through": at(900, middle), "to": at(900, 1050)},
            {"kind": "line", "to": at(inner, 1050)},
            {"kind": "arc", "through": at(inner, middle), "to": at(inner, 200)},
            {"kind": "line", "to": at(900, 200)},
        ]
        profile = {"kind": "curve", "start": at(900, 200), "segments": lines}
        placement = {"translation_mm": [-200, 0, 0], "rotation_xyzw": turned}
        return {
            "op": "extrude",
            "id": "skin",
            "profile": profile,
            "distance": 400,
            "placement": placement,
        }

    def outline(more):
        """120 mm to each side and from 500 to 760 mm, with corners of 30 mm."""
        w, low, high, r = 120 + more, 500 - more, 760 + more, 30 + more
        near, k = r * (1 - math.sqrt(0.5)), 30
        side = [[w - dent * math.sin(math.pi * i / k) ** 2, 536 + 60 * i / k] for i in range(k + 1)]
        right = [
            {"kind": "line", "to": side[0]},
            {"kind": "spline", "through": side[1:-1], "to": side[-1]},
        ]
        segments = [
            {"kind": "line", "to": [w - r, low]},
            {"kind": "arc", "through": [w - near, low + near], "to": [w, low + r]},
            *(right if dent and not more else []),
            {"kind": "line", "to": [w, high - r]},
            {"kind": "arc", "through": [w - near, high - near], "to": [w - r, high]},
            {"kind": "line", "to": [r - w, high]},
            {"kind": "arc", "through": [near - w, high - near], "to": [-w, high - r]},
            {"kind": "line", "to": [-w, low + r]},
            {"kind": "arc", "through": [near - w, low + near], "to": [r - w, low]},
        ]
        return {"kind": "curve", "start": [r - w, low], "segments": segments}

    side = {"translation_mm": [0, 1000, 0], "rotation_xyzw": (math.sqrt(0.5), 0, 0, math.sqrt(0.5))}
    crease = {
        "op": "crease_line",
        "id": "crease",
        "target": "skin",
        "line": {"start": [-190, 600], "segments": [{"kind": "line", "to": [190, 610]}]},
        "placement": side,
        "side": "right",
        "depth": 6,
        "steep_width": 20,
        "run_out_width": 60,
        "fade_length": 60,
        "bottom_radius": 10,
    }
    opening = {
        "op": "recess",
        "id": "opening",
        "target": "crease",
        "profile": outline(3),
        "placement": side,
        "depth": 30,
        "rim_radius": 2,
    }
    cut = {
        "op": "extrude",
        "id": "cut",
        "profile": outline(0),
        "distance": 500,
        "placement": side,
    }
    door = {"op": "intersect", "id": "door", "target": "crease", "tools": ["cut"]}
    edges = {
        "minimum_mm": [-300, 700, 400],
        "maximum_mm": [300, 920, 900],
        "expected_count": 28 if dent else 24,
        "on": ["crease", "cut"],
    }
    rounds = {"op": "fillet", "id": "rounds", "target": "door", "size": 2, "edges": edges}
    return [skin(60), crease, opening], [skin(20), crease, cut, door, rounds]


def test_a_crease_across_the_gap_is_no_flaw_but_a_dent_beside_it_is():
    """The rounds start further out where the skin leans, so their border bends at a crease."""
    from ves.cad.fit_kernel import measure_line, read_line
    from ves.cad.kernel import evaluate

    def built(steps):
        return evaluate(load_recipe(part_recipe(*steps)))

    faces = {
        "minimum_mm": (-300, 850, 400),
        "maximum_mm": (300, 920, 900),
        "facing": (0, 1, 0),
        "within_degrees": 30,
        "expected_count": 5,
    }
    rule = SeamLine(
        faces_b=faces, depth_mm=5, gap_mm=3, gap_tolerance_mm=0.5, flush_tolerance_mm=0.5
    )
    body, door = (built(steps) for steps in creased_pair())
    found = read_line(body, door, rule)["line"]
    assert found["faults"] == []
    assert found["gap_smallest"]["value"] == pytest.approx(3, abs=1e-3)
    assert found["gap_largest"]["value"] == pytest.approx(3, abs=1e-3)
    dented = read_line(body, built(creased_pair(dent=0.4)[1]), rule)["line"]
    assert [fault["kind"] for fault in dented["faults"]] == ["dent"]
    assert 0.1 < dented["deepest_dent"]["value"] < 0.4
    assert abs(dented["deepest_dent"]["at_mm"][2] - 566) < 10
    # A scoop in the edge alone. It ends above the depth where the wall is read.
    from build123d import Cylinder, Pos, Rot

    scoop = Pos(120 - 2.3 + 40, 894, 640) * Rot(90, 0, 0) * Cylinder(40, 6)
    scooped = (door[0] - scoop).solid()
    skin = [face for face in scooped.faces() if face.normal_at().Y > 0.85]
    skin = sorted(skin, key=lambda face: face.area)[-5:]
    none = {"overlap_mm3": 0, "overlap_bounds": None}
    found = measure_line(skin, [body[0]], [scooped], rule, none)
    assert {fault["kind"] for fault in found["faults"]} == {"dent", "uneven_round", "kink"}
    assert found["deepest_dent"]["value"] == pytest.approx(0.3, abs=0.05)


@pytest.mark.parametrize("low", [0, 0.3])
def test_a_face_that_ends_in_a_point_at_the_line_is_read(low):
    """At the nose of a hood a strip of skin, 218 mm long, narrowed to nothing at its ends."""
    from build123d import Box, Pos, Rot

    from ves.cad import fit_kernel

    # The crease leaves the edge of the door at y = 0, by 1.5 degrees. The skin falls beyond it.
    falling = Rot(0, 0, 1.5) * Rot(0, 5, 0) * Pos(0, 0, -200) * Box(900, 900, 400)
    flat = Pos(0, 0, -200) * Box(900, 900, 400)
    door = (Pos(-100, 100, -10) * Box(200, 200, 40)) & falling & flat
    body = Pos(0, 0, -low) * ((Pos(103, 100, -10) * Box(200, 260, 40)) & falling)
    skins = [face for face in door.faces() if face.normal_at().Z > 0.9]
    assert len(skins) == 2
    everything = {"minimum_mm": (-1e3,) * 3, "maximum_mm": (1e3,) * 3, "expected_count": 2}
    limits = {"gap_mm": 3, "gap_tolerance_mm": 0.5, "flush_tolerance_mm": 0.5}
    rule = SeamLine(faces_b=everything, depth_mm=0.4, step_mm=1, **limits)
    none = {"overlap_mm3": 0, "overlap_bounds": None}
    places = fit_kernel._read_line(skins, body.solids(), door.solids(), rule, none)["places"]
    beside = [p for p in places if abs(p["at_mm"][0]) < 0.1 and 0.2 < p["at_mm"][1] < 150]
    assert len(beside) > 120
    assert {place["fault"] for place in beside} == {None}  # the first few were no_skin
    assert all(place["flush_mm"] == pytest.approx(-low, abs=0.02) for place in beside)
    assert all(abs(place["slope_degrees"]) < 0.2 for place in beside)


def beside_a_flat_door(wide, drop, sheet=0.0, depth=0.4):
    """The middle of a door's edge, 3 mm from a body whose skin sinks by drop over its last mm."""
    from build123d import Box, Plane, Polyline, Pos, extrude, make_face

    from ves.cad import fit_kernel

    thick = sheet or 20
    under = [(203, -thick), (3 + wide, -thick), (3, -drop - thick)] if sheet else [(203, -thick)]
    under = under if sheet else [*under, (3, -thick)]
    skin = make_face(Polyline((3, -drop), (3 + wide, 0), (203, 0), *under, close=True))
    body = extrude(Plane.XZ * skin, 150, both=True).solid()
    door = (Pos(-100, 0, -thick / 2) * Box(200, 300, thick)).solid()
    faces = [face for face in door.faces() if face.normal_at().Z > 0.9]
    everything = {"minimum_mm": (-1e3,) * 3, "maximum_mm": (1e3,) * 3, "expected_count": 1}
    limits = {"gap_mm": 3, "gap_tolerance_mm": 0.5, "flush_tolerance_mm": 0.5}
    rule = SeamLine(faces_b=everything, depth_mm=depth, **limits)
    none = {"overlap_mm3": 0, "overlap_bounds": None}
    places = fit_kernel._read_line(faces, [body], [door], rule, none)["places"]
    near = [one for one in places if abs(one["at_mm"][0]) < 0.01 and abs(one["at_mm"][1]) < 20]
    return near[len(near) // 2]


@pytest.mark.parametrize("wide, drop", [(8, 2.5), (8, 1), (4, 1.5), (20, 2.5)])
@pytest.mark.parametrize("sheet, depth", [(0, 0.4), (0, 2), (1, 0.4)])
def test_a_skin_that_sinks_before_the_gap_is_not_its_wall(wide, drop, sheet, depth):
    """The line at a small depth meets that skin first; the edge of the part lies before it."""
    place = beside_a_flat_door(wide, drop, sheet, depth)
    assert place["fault"] is None
    assert place["gap_mm"] == pytest.approx(3, abs=0.01)
    assert place["flush_mm"] < -0.5
    assert place["slope_degrees"] == pytest.approx(math.degrees(math.atan(drop / wide)), abs=0.1)


@pytest.mark.parametrize(
    "wide, drop, depth, fault",
    [(1, 1, 0.4, None), (1, 0.4, 2, None), (1, 0.5, 0.4, "no_skin"), (2, 1.5, 5, "no_skin")],
)
def test_a_narrow_slope_at_the_edge_of_the_neighbour_is_never_its_skin(wide, drop, depth, fault):
    """A steep or small one is a chamfer. Of any other nothing tells whether it is a flaw."""
    place = beside_a_flat_door(wide, drop, depth=depth)
    assert place["fault"] == fault
    if not fault:
        assert place["flush_mm"] == pytest.approx(0, abs=1e-6)
        assert place["slope_degrees"] == pytest.approx(0, abs=1e-6)


@pytest.mark.parametrize("wide, angle", [(4, 39), (2.2, 25), (3, 37), (3.5, 39)])
@pytest.mark.parametrize("depth", [0.4, 2, 5])
def test_a_wide_slope_at_the_edge_of_the_neighbour_is_told(wide, angle, depth):
    """The place where the skins are compared lay beyond it, so the parts were flush."""
    place = beside_a_flat_door(wide, wide * math.tan(math.radians(angle)), depth=depth)
    assert place["fault"] is None and place["gap_mm"] == pytest.approx(3, abs=0.01)
    assert place["slope_degrees"] == pytest.approx(angle, abs=0.1)


def test_the_normal_at_the_pole_of_a_rounded_corner_points_outwards():
    """One way on the surface has no length there; from both, 8 of 48 places gave the inside."""
    from build123d import Box, GeomType, Vector, fillet
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d

    from ves.cad.fit_kernel import _Skin

    corners = fillet(Box(60, 40, 20).edges(), 5).faces().filter_by(GeomType.SPHERE)
    assert len(corners) == 8
    for face in corners:
        for edge in face.edges():
            for share in (edge.param_at(0), edge.param_at(1)):
                at = Vector(BRepAdaptor_Curve(edge.wrapped).Value(share))
                place = BRepAdaptor_Curve2d(edge.wrapped, face.wrapped).Value(share)
                middle = Vector(*(max(-m, min(m, x)) for x, m in zip(at, (25, 15, 5), strict=True)))
                out = (at - middle).normalized()
                normal = _Skin(face).normal_near(at, place.X(), place.Y())
                assert normal.dot(out) == pytest.approx(1)


@pytest.mark.parametrize("fall", [3, 25, -10])
@pytest.mark.parametrize("wide", [0.02, 0.2, 1, 1.9, 4])
def test_a_narrow_flat_strip_does_not_hide_the_skin_behind_it(fall, wide):
    """A door whose skin fell away right behind such a strip was flush, without a slope."""
    from build123d import Box, Pos, Rot

    from ves.cad import fit_kernel

    turned = Pos(0, 100 - wide, 0) * Rot(fall, 0, 0)
    if fall > 0:
        door = Pos(0, 50, -30) * Box(200, 100, 60) - turned * Pos(0, -500, 50) * Box(
            2000, 1000, 100
        )
    else:
        door = Pos(0, 50, -30) * Box(200, 100, 60) + (
            turned * Pos(0, -40, -20) * Box(200, 80, 40) & Pos(0, 50, 0) * Box(200, 100, 90)
        )
    door = max(door.solids(), key=lambda solid: solid.volume)
    skins = [face for face in door.faces() if face.normal_at().Z > 0.8]
    everything = {"minimum_mm": (-1e3,) * 3, "maximum_mm": (1e3,) * 3, "expected_count": 2}
    limits = {"gap_mm": 3, "gap_tolerance_mm": 0.5, "flush_tolerance_mm": 0.5}
    rule = SeamLine(faces_b=everything, depth_mm=0.4, **limits)
    body = [Pos(0, 153, -30) * Box(300, 100, 60)]
    none = {"overlap_mm3": 0, "overlap_bounds": None}
    places = fit_kernel._read_line(skins, body, [door], rule, none)["places"]
    near = [p for p in places if abs(p["at_mm"][1] - 100) < 0.01 and abs(p["at_mm"][0]) < 70]
    assert len(near) > 60
    # A wide one is a crease along the edge.
    assert {place["fault"] for place in near} == {"no_skin" if wide < 2 else None}
