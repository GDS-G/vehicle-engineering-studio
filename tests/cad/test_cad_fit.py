"""Fit measurements on invented shapes whose gap and overlap are known without the kernel."""

import json
import math
import shutil
import subprocess
import sys

import pytest

from ves.assembly import Transform
from ves.cad import CadError
from ves.cad.fit import FitMeasurement, measure_fit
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
