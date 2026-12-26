"""Kernel results compared with volumes and positions derived without the kernel."""

import hashlib
import importlib.util
import itertools
import json
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from ves.assembly import Assembly, PartDefinition
from ves.cad import TOLERANCES, CadError
from ves.cad.fixtures import (
    LOFT_SECTIONS,
    RIM,
    SPOKE_ROOT,
    SPOKE_TIP,
    barrel_points,
    fixture_text,
)
from ves.cad.worker import load_recipe, run_recipe
from ves.process import MEMORY_LIMITED

pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]
FOLDER = Path(__file__).resolve().parents[2] / "fixtures" / "cad"
PI = math.pi
H = math.sqrt(0.5)
SQUARE = {"kind": "rectangle", "width": 10, "height": 10}


def recipe(*steps, **changes) -> dict:
    return {**json.loads(fixture_text("box")), "steps": list(steps), "sockets": [], **changes}


def box(name="box", size=(10, 10, 10), at=(0, 0, 0)) -> dict:
    return {
        "op": "extrude",
        "id": name,
        "profile": {"kind": "rectangle", "width": size[0], "height": size[1]},
        "distance": size[2],
        "placement": {"translation_mm": at},
    }


def solids(*steps, **changes):
    from ves.cad.kernel import evaluate

    return evaluate(load_recipe(recipe(*steps, **changes)))


def volume(*steps, **changes) -> float:
    return sum(s.volume for s in solids(*steps, **changes))


def fails(code, *steps, step_id=None, **changes) -> str:
    with pytest.raises(CadError) as caught:
        solids(*steps, **changes)
    assert caught.value.code == code, str(caught.value)
    if step_id:
        assert caught.value.step_id == step_id
    return caught.value.message


def simpson(function, low, high, count=2000) -> float:
    step = (high - low) / count
    inner = sum((4 if i % 2 else 2) * function(low + i * step) for i in range(1, count))
    return (function(low) + inner + function(high)) * step / 3


def ring_volume(points) -> float:
    """Pappus: a closed (radius, height) polygon turned once about radius 0."""
    ring = [*points, points[0]]
    moment = 0.0
    for (r0, y0), (r1, y1) in zip(ring, ring[1:], strict=False):
        moment += (r0 + r1) * (r0 * y1 - r1 * y0) / 6
    return abs(2 * PI * moment)


def expected_rim_volume() -> float:
    r = RIM
    x0, x1 = r["spoke_start_x_mm"], r["spoke_end_x_mm"]

    def at(x, key):
        return SPOKE_ROOT[key] + (SPOKE_TIP[key] - SPOKE_ROOT[key]) * (x - x0) / (x1 - x0)

    # Visible spoke volume between the hub cylinder and the barrel's inner wall. The spoke lies
    # wholly inside the hub's axial range and ends inside the barrel wall, so nothing else overlaps.
    def ring(radius):
        half = PI / 5
        for _ in range(60):  # Angle at which the arc leaves the tapered side of the spoke.
            half = math.asin(at(radius * math.cos(half), "width") / 2 / radius)
        return simpson(lambda t: at(radius * math.cos(t), "height") * radius, -half, half, 40)

    hub, inner = r["hub_radius_mm"], r["seat_radius_mm"] - r["wall_mm"]
    spokes = r["spoke_count"] * simpson(ring, hub, inner, 400)
    depth = r["hub_outboard_y_mm"] - r["hub_inboard_y_mm"]
    bore, c = r["bore_radius_mm"], r["bore_chamfer_mm"]
    holes = bore**2 + r["bolt_count"] * r["bolt_hole_radius_mm"] ** 2
    chamfer = 2 * PI * (bore + c / 3) * c * c / 2
    return ring_volume(barrel_points()) + PI * (hub**2 - holes) * depth - chamfer + spokes


def expected_loft_volume() -> float:
    """Three evenly spaced sections give a quadratic blend of each ellipse radius."""

    def blend(index, s):
        a, b, c = (row[index] for row in LOFT_SECTIONS)
        return 2 * a * (s - 0.5) * (s - 1) - 4 * b * s * (s - 1) + 2 * c * s * (s - 0.5)

    return simpson(lambda s: PI * blend(3, s) * blend(4, s) * LOFT_SECTIONS[-1][0], 0, 1)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    folder = tmp_path_factory.mktemp("cad")
    names = ("box", "rim", "loft")
    with ThreadPoolExecutor(3) as pool:
        runs = pool.map(lambda n: run_recipe(FOLDER / f"{n}.json", folder / n), names)
        return dict(zip(names, runs, strict=True))


@pytest.mark.parametrize(
    ("name", "expected", "relative"),
    [
        ("box", 6000.0, 1e-9),
        ("rim", expected_rim_volume(), 1e-6),
        # The kernel approximates ellipses with B-splines when lofting.
        ("loft", expected_loft_volume(), 1e-5),
    ],
)
def test_fixture_volume_matches_independent_value(built, name, expected, relative):
    assert built[name].report.measured.volume_mm3 == pytest.approx(expected, rel=relative)


@pytest.mark.parametrize("name", ["box", "rim", "loft"])
def test_fixture_round_trip_files_and_part_contract(built, name):
    result = built[name]
    names = {"recipe.json", "part.step", "part.brep", "report.json", "part.json", "worker.log"}
    assert {p.name for p in result.output.iterdir()} == names
    assert result.report.measured.solids == 1 and result.report.tolerances == TOLERANCES
    for artifact in result.report.artifacts:
        data = (result.output / artifact.file).read_bytes()
        assert artifact.sha256 == "sha256:" + hashlib.sha256(data).hexdigest()
        assert artifact.size_bytes == len(data)
        assert artifact.measured.valid and artifact.measured.solids == 1
        for key, limit in TOLERANCES.items():
            assert getattr(artifact.deviation, key) <= limit
    part = PartDefinition.model_validate_json((result.output / "part.json").read_bytes())
    assert part == result.part and part.bounds == result.report.measured.bounds
    assert [a.artifact_id for a in part.artifacts] == [a.sha256 for a in result.report.artifacts]
    assert part.parameters == result.recipe.parameters and part.sockets == result.recipe.sockets
    assert part.mass_kg is None and part.unknown_reasons["mass_kg"]
    assert "SYNTHETIC" in part.provenance and result.report.recipe_digest in part.provenance
    Assembly(parts=[part])


def test_rim_dimensions_and_bolt_pattern_from_the_step_file(built):
    from build123d import GeomType, Vector, import_step

    shape = import_step(built["rim"].output / "part.step")
    box = shape.bounding_box()
    assert tuple(box.min) == pytest.approx((-246, -115, -246), abs=1e-4)
    assert tuple(box.max) == pytest.approx((246, 115, 246), abs=1e-4)
    holes = [
        f for f in shape.faces()
        if f.geom_type == GeomType.CYLINDER and abs(f.radius - RIM["bolt_hole_radius_mm"]) < 1e-6
    ]  # fmt: skip
    centers = [f.axis_of_rotation.position for f in holes]
    assert len(centers) == RIM["bolt_count"]
    assert all(math.hypot(c.X, c.Z) == pytest.approx(56, abs=1e-6) for c in centers)
    angles = sorted(math.degrees(math.atan2(c.Z, c.X)) % 360 for c in centers)
    gaps = [(b - a) % 360 for a, b in zip(angles, [*angles[1:], angles[0]], strict=True)]
    assert gaps == pytest.approx([72] * 5, abs=1e-6)
    # Probe the solid: metal in every spoke, open windows between them, a hollow barrel.
    body = shape.solids()[0]
    for i in range(10):
        turn = i * PI / 5
        point = Vector(150 * math.cos(turn), 62, 150 * math.sin(turn))
        assert body.is_inside(point) is (i % 2 == 0)
    assert body.is_inside(Vector(202, 0, 0)) and not body.is_inside(Vector(150, 0, 0))


def test_loft_passes_through_its_middle_section(built):
    from build123d import Vector, import_brep

    body = import_brep(built["loft"].output / "part.brep").solids()[0]
    x, y, z, a, b = LOFT_SECTIONS[1]
    for turn in range(0, 360, 30):
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        assert body.is_inside(Vector(x, y + 0.999 * a * c, z + 0.999 * b * s))
        assert not body.is_inside(Vector(x, y + 1.001 * a * c, z + 1.001 * b * s))


def test_regeneration_and_concurrent_runs_agree(built, tmp_path):
    with ThreadPoolExecutor(3) as pool:
        runs = list(
            pool.map(lambda i: run_recipe(FOLDER / "rim.json", tmp_path / f"r{i}"), range(3))
        )
    first = built["rim"].report.measured
    for run in runs:
        measured = run.report.measured
        assert run.report.recipe_digest == built["rim"].report.recipe_digest
        assert measured.volume_mm3 == pytest.approx(first.volume_mm3, rel=1e-9)
        assert measured.faces == first.faces


def test_revolve_partial_turn_and_either_winding():
    points = [(10, 0), (14, 0), (14, 6), (10, 6)]
    for ring in (points, points[::-1]):
        step = {
            "op": "revolve", "id": "r", "axis": {"direction": (0, 1, 0)}, "angle_rad": PI / 2,
            "profile": {"kind": "polygon", "points": ring},
        }  # fmt: skip
        assert volume(step) == pytest.approx(ring_volume(points) / 4)
        step = {"op": "extrude", "id": "e", "distance": 5, "profile": step["profile"]}
        assert volume(step) == pytest.approx(4 * 6 * 5)


def test_curve_profile_with_line_and_arc():
    profile = {
        "kind": "curve",
        "start": (-10, 0),
        "segments": [
            {"kind": "line", "to": (10, 0)},
            {"kind": "arc", "through": (0, 10), "to": (-10, 0)},
        ],
    }
    step = {"op": "extrude", "id": "e", "distance": 4, "profile": profile}
    assert volume(step) == pytest.approx(PI * 100 / 2 * 4)


def test_spline_profile_loft_is_a_prism_between_equal_sections():
    profile = {
        "kind": "curve",
        "start": (0, 0),
        "segments": [
            {"kind": "line", "to": (40, 0)},
            {"kind": "spline", "through": [(30, 12), (10, 15)], "to": (0, 0)},
        ],
    }
    area = volume({"op": "extrude", "id": "e", "distance": 1, "profile": profile})
    sections = [
        {"profile": profile, "placement": {"translation_mm": (0, 0, z)}} for z in (0, 20, 50)
    ]
    assert volume({"op": "loft", "id": "l", "sections": sections}) == pytest.approx(50 * area)


def test_sweeps_match_area_times_path_length():
    bend = {"kind": "polyline", "points": [(0, 0, 0), (100, 0, 0), (100, 80, 0)]}
    step = {"op": "sweep", "id": "s", "profile": {"kind": "circle", "radius": 5}, "path": bend}
    assert volume({**step, "x_axis": (0, 0, 1)}) == pytest.approx(PI * 25 * 180, rel=1e-6)
    curve = {"kind": "spline", "points": [(0, 0, 0), (100, 0, 0), (200, 60, 30)]}
    swept = solids({**step, "path": curve, "x_axis": (0, 0, 1)})[0]
    from build123d import Edge

    length = Edge.make_spline(curve["points"]).length
    assert swept.volume == pytest.approx(PI * 25 * length, rel=1e-4)


def test_booleans_and_placement():
    a, b = box("a"), box("b", at=(5, 0, 0))
    for op, expected in (("union", 1500), ("cut", 500), ("intersect", 500)):
        assert volume(a, b, {"op": op, "id": "x", "target": "a", "tools": ["b"]}) == pytest.approx(
            expected
        )
    turned = {"rotation_xyzw": (0, H, 0, H), "translation_mm": (1, 2, 3)}  # Local Z to part X.
    placed = solids(
        box(size=(2, 4, 6)), {"op": "place", "id": "p", "target": "box", "transform": turned}
    )
    bounds = placed[0].bounding_box()
    assert tuple(bounds.min) == pytest.approx((1, 0, 2), abs=1e-5)
    assert tuple(bounds.max) == pytest.approx((7, 4, 4), abs=1e-5)


def ring(name) -> dict:
    """A ring about the part Y axis: center circle radius 6, tube radius 2."""
    profile = {"kind": "circle", "center": (6, 0), "radius": 2}
    return {"op": "revolve", "id": name, "profile": profile, "axis": {"direction": (0, 1, 0)}}


def two_rings(op, move, turn=(0, 0, 0, 1)) -> list[dict]:
    transform = {"translation_mm": move, "rotation_xyzw": turn}
    return [
        ring("a"),
        ring("b"),
        {"op": "place", "id": "moved", "target": "b", "transform": transform},
        {"op": op, "id": "x", "target": "a", "tools": ["moved"]},
    ]


def circles_overlap(r, s, d) -> float:
    if d >= r + s:
        return 0.0
    if d <= abs(r - s):
        return PI * min(r, s) ** 2
    a, b = (d * d + r * r - s * s) / (2 * d * r), (d * d + s * s - r * r) / (2 * d * s)
    kite = math.sqrt((r + s - d) * (d + r - s) * (d - r + s) * (d + r + s)) / 2
    return r * r * math.acos(a) + s * s * math.acos(b) - kite


def side_by_side_overlap(d) -> float:
    """Two test rings with parallel axes a distance d apart, sliced across the axis."""

    def area(y):
        w = math.sqrt(max(0.0, 4 - y * y))
        out, hole = 6 + w, 6 - w
        both = circles_overlap(out, out, d) + circles_overlap(hole, hole, d)
        return both - 2 * circles_overlap(out, hole, d)

    return simpson(area, -2, 2, 4000)


def crossed_overlap(shift, count=600) -> float:
    """The second ring turned to the X axis and moved along Y: exact in y, summed over x and z."""
    total, dx, dz = 0.0, 4 / count, 16 / count
    for i in range(count):
        x = -2 + (i + 0.5) * dx
        g = math.sqrt(4 - x * x)
        for k in range(count):
            z = -8 + (k + 0.5) * dz
            gap = 4 - (math.hypot(x, z) - 6) ** 2
            far = (6 + g) ** 2 - z * z
            if gap <= 0 or far <= 0:
                continue
            half, far = math.sqrt(gap), math.sqrt(far)
            near = math.sqrt(max(0.0, (6 - g) ** 2 - z * z))
            for low, high in ((shift - far, shift - near), (shift + near, shift + far)):
                total += max(0.0, min(half, high) - max(-half, low))
    return total * dx * dz


RING = 2 * PI**2 * 6 * 4
REFUSED = {"boolean_mismatch", "self_intersection", "invalid_solid"}


def right_or_refused(expected, steps, slack=0.02):
    """The kernel may fail on a hard case, but a wrong shape must never be accepted."""
    for count in range(1, 6):
        try:
            found = volume(*steps, expected_solids=count)
        except CadError as error:
            if error.code == "solid_count":
                continue
            assert error.code in REFUSED, str(error)
            return
        assert found == pytest.approx(expected, abs=slack)
        return
    pytest.fail("No solid count was accepted")


@pytest.mark.parametrize(
    ("op", "move", "turn", "expected"),
    [
        ("union", (8, 0, 0), (0, 0, H, H), lambda: 2 * RING),  # The tubes only touch.
        ("union", (0, 0, 2), (0, 0, 0, 1), lambda: 2 * RING - side_by_side_overlap(2)),
        ("intersect", (0, 0, -2), (0, 0, 0, 1), lambda: side_by_side_overlap(2)),
        ("cut", (-1, 0, 0), (0, H, 0, H), lambda: RING - side_by_side_overlap(1)),
        ("cut", (0, 0, -1), (0, 0, 0, 1), lambda: RING - side_by_side_overlap(1)),
    ],
)
def test_wrong_ring_results_are_never_accepted(op, move, turn, expected):
    right_or_refused(expected(), two_rings(op, move, turn))


def test_overlapping_rings_left_unjoined_are_never_accepted():
    turn = (0, 0, math.sin(PI / 8), math.cos(PI / 8))
    # 929.08 is a two-million-point estimate from the ring formula, good to 0.41 mm3.
    right_or_refused(929.08, two_rings("union", (-3.06, 5.75, 4.71), turn), slack=0.5)


@pytest.mark.parametrize("shift", [6, -3])
def test_overlapping_cut_is_not_reported_as_no_effect(shift):
    steps = two_rings("cut", (0, shift, 0), (0, 0, H, H))
    assert volume(*steps) == pytest.approx(RING - crossed_overlap(shift), abs=0.1)


HALF_DISC = {
    "kind": "curve",
    "start": (0, -5),
    "segments": [{"kind": "arc", "through": (5, 0), "to": (0, 5)}, {"kind": "line", "to": (0, -5)}],
}
TOOLS = {
    "ring": ring("b"),
    "ball": {"op": "revolve", "id": "b", "profile": HALF_DISC, "axis": {"direction": (0, 1, 0)}},
    "rod": {
        "op": "extrude",
        "id": "b",
        "profile": {"kind": "circle", "radius": 4},
        "distance": 10,
    },
}


# The six cuts in docs/reviews/VES-0023-cad-boolean-fault.md. Overlaps come from 20 million sample
# points each, with a standard error of 0.06 mm3 or less.
@pytest.mark.parametrize(
    ("tool", "move", "turn", "overlap"),
    [
        (
            "rod",
            (-2.3046204325783726, 0.37646831521328394, 1.9909516961312512),
            (0.2672432486324466, -0.7794495842722629, 0.5090532444243, 0.24880551838588075),
            44.57,
        ),
        (
            "ball",
            (-0.7995652709600627, -3.2405583277380696, 0.49633300611778886),
            (0.16711836300796587, 0.13827697604964972, 0.9210139929234448, 0.32354930919307334),
            18.16,
        ),
        (
            "ball",
            (-2.058605170806407, -5.348501183553466, -5.680461976777908),
            (-0.08390428774557566, -0.01757317332010917, -0.02370442873916318, 0.9960368236845056),
            20.48,
        ),
        ("ring", (0, -2, 0), (0, 0, 0.7071067811865475, 0.7071067811865476), 83.33),
        (
            "ring",
            (2.989616319908592, -2.455395828122944, 5.375476470962127),
            (-0.4905334303844377, 0.4823067839481656, -0.7152409891906095, 0.12323736127689577),
            74.82,
        ),
        (
            "ring",
            (4.252571979281306, -5.866408937476099, -4.725052370536899),
            (0.21047264566534826, -0.006632395871245551, -0.21767291056865948, 0.9530350364788297),
            9.93,
        ),
    ],
)
def test_reviewed_cuts_are_right_or_named_as_mismatch(tool, move, turn, overlap):
    steps = two_rings("cut", move, turn)
    steps[1] = TOOLS[tool]
    if overlap == 74.82:  # The kernel gets this one wrong, so a refusal is the safe result.
        right_or_refused(RING - overlap, steps, slack=0.3)
    else:
        assert volume(*steps) == pytest.approx(RING - overlap, abs=0.3)


def primitive(name):
    from build123d import Box, Cone, Cylinder, Sphere, Torus

    shape = {
        "S": lambda: Sphere(5),
        "C": lambda: Cylinder(5, 20),
        "B": lambda: Box(10, 10, 10),
        "T": lambda: Torus(8, 3),
        "K": lambda: Cone(6, 2, 12),
    }[name]
    return shape().solid()


PRIMITIVE_VOLUME = {
    "S": 500 * PI / 3,
    "C": 500 * PI,
    "B": 1000.0,
    "T": 144 * PI**2,
    "K": 208 * PI,
}
# Steps that the kernel wrapper got wrong or that damaged its input shapes before VES-0022.
KNOWN_FAILURES = """
unionST3 unionCT2 unionBT4 unionTS3 unionTC2 unionTB4 unionTK1 unionTK4 unionKT3 unionKT4
cutSB0 cutTS1 cutTS3 cutTC1 cutTC2 cutTC3 cutTB4 cutTT2 cutTK1 cutTK2 cutTK3 cutTK4
intersectSS0 intersectSS1 intersectSB0
""".split()
ALL_PAIRS = [
    f"{op}{a}{b}{place}"
    for op in ("union", "cut", "intersect")
    for a in PRIMITIVE_VOLUME
    for b in PRIMITIVE_VOLUME
    for place in range(5)
]
SWEEP = ALL_PAIRS if os.environ.get("VES_CAD_FULL_SWEEP") == "1" else KNOWN_FAILURES


def combine(op, first, second):
    from ves.cad import kernel

    step = SimpleNamespace(op=op, target="a", tools=["b"])
    try:
        result = kernel._boolean(step, {"a": [first], "b": [second]})
        kernel.check_solids(result)
    except CadError as error:
        return error.code
    return sum(adaptive_volume(s) for s in result)


def adaptive_volume(solid) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid.wrapped, props, 1e-9, False, False)
    return props.Mass()


@pytest.mark.parametrize("case", SWEEP)
def test_primitive_pairs_agree_and_leave_inputs_unchanged(case):
    from build123d import Pos, Rot

    op, a, b, place = case[:-3], case[-3], case[-2], int(case[-1])
    places = [
        Pos(8, 0, 0),
        Pos(3, 4, 0),
        Pos(0, 0, 7) * Rot(30, 0, 0),
        Pos(1, 2, 3) * Rot(10, 50, 20),
        Rot(90, 0, 0),
    ]
    first, second = primitive(a), (places[place] * primitive(b)).solid()
    found = combine(op, first, second)
    for solid, name in ((first, a), (second, b)):
        assert solid.is_valid
        assert adaptive_volume(solid) == pytest.approx(PRIMITIVE_VOLUME[name], rel=1e-9)
    if case not in KNOWN_FAILURES and found in ("no_effect", "empty_result", "self_intersection"):
        pytest.skip(f"Refused safely with {found}")
    assert not isinstance(found, str), found
    # Compare with a different operation on fresh shapes, so that one fault cannot hide itself.
    first, second = primitive(a), (places[place] * primitive(b)).solid()
    if op == "union":
        rest, total = combine("cut", second, first), PRIMITIVE_VOLUME[a]
        rest = rest if isinstance(rest, str) else -rest
    else:
        other = "cut" if op == "intersect" else "intersect"
        rest, total = combine(other, first, second), PRIMITIVE_VOLUME[a]
    rest = 0.0 if rest == "empty_result" else rest
    if case not in KNOWN_FAILURES and rest in ("no_effect", "self_intersection"):
        pytest.skip(f"Nothing to compare with: the second operation gave {rest}")
    assert not isinstance(rest, str), rest
    assert found + rest == pytest.approx(total, rel=1e-5)


def test_sphere_pair_and_ring_cuts_match_formulas():
    assert combine("intersect", primitive("S"), moved("S", (8, 0, 0))) == pytest.approx(
        PI * 4 * (64 + 160) / 96, rel=1e-6
    )

    def area(z):
        w, r = math.sqrt(max(0.0, 9 - z * z)), math.sqrt(25 - z * z)
        return circles_overlap(8 + w, r, 5) - circles_overlap(8 - w, r, 5)

    shared, both = simpson(area, -3, 3, 4000), PRIMITIVE_VOLUME["T"] + PRIMITIVE_VOLUME["S"]
    for op, expected in (("cut", PRIMITIVE_VOLUME["T"] - shared), ("union", both - shared)):
        found = combine(op, primitive("T"), moved("S", (3, 4, 0)))
        assert found == pytest.approx(expected, abs=0.01)


def moved(name, by):
    from build123d import Pos

    return (Pos(*by) * primitive(name)).solid()


def test_boolean_check_catches_planted_faults():
    from ves.cad.kernel import _check_boolean

    a, b = primitive("B"), moved("B", (5, 0, 0))
    joined = moved_box((15, 10, 10), (2.5, 0, 0))
    left, shared = moved_box((5, 10, 10), (-2.5, 0, 0)), moved_box((5, 10, 10), (2.5, 0, 0))
    assert _check_boolean("union", [a], [b], [joined])
    assert _check_boolean("cut", [a], [b], [left])
    assert _check_boolean("intersect", [a], [b], [shared])
    faults = [
        ("union", [a]),
        ("union", [a, b]),  # Overlapping solids that were never joined.
        ("cut", [shared]),
        ("cut", [a]),
        ("intersect", [left]),
        ("intersect", []),
        ("intersect", [moved_box((4.9, 10, 10), (2.45, 0, 0))]),  # A thin slab is missing.
    ]
    stray = moved_box((8, 8, 8), (40, 0, 0))
    faults += [("union", [joined, stray]), ("cut", [left, stray]), ("intersect", [shared, stray])]
    # Stray pieces within the bounds, too small for the spread points to find.
    crumb = moved_box((0.5, 0.5, 0.5), (4, 4, 4))
    faults += [("cut", [left, crumb]), ("intersect", [moved_box((1, 1, 1), (1, 1, 1))])]
    for op, wrong in faults:
        with pytest.raises(CadError) as caught:
            _check_boolean(op, [a], [b], wrong)
        assert caught.value.code == "boolean_mismatch"


def test_a_failed_union_in_a_middle_step_is_refused(monkeypatch):
    """Only changed faces are checked there, and the faces of the tools count as changed."""
    from build123d import Box, Pos

    from ves.cad import kernel

    first, second = Box(10, 10, 10).solid(), (Pos(5, 4, 3) * Box(10, 10, 10)).solid()
    assert kernel._is_clean([first], [first])
    assert not kernel._is_clean([first, second], [first])

    combine = kernel._combine

    def fail_to_join(op, target, tools, fuzzy=0):
        return [*target, *tools] if op == "union" else combine(op, target, tools, fuzzy)

    monkeypatch.setattr(kernel, "_combine", fail_to_join)
    monkeypatch.setattr(kernel, "_check_boolean", lambda *args: True)
    fails(
        "self_intersection",
        box(),
        box("b", at=(3, 2, 1)),
        {"op": "union", "id": "joined", "target": "box", "tools": ["b"]},
        {
            "op": "extrude",
            "id": "drill",
            "profile": {"kind": "circle", "radius": 1},
            "distance": 90,
        },
        {"op": "cut", "id": "last", "target": "joined", "tools": ["drill"]},
        step_id="joined",
        expected_solids=2,
    )


def test_the_last_step_gets_the_full_check(monkeypatch):
    from ves.cad import kernel

    seen, check = [], kernel.check_solids
    monkeypatch.setattr(
        kernel, "check_solids", lambda s, checked=(): (seen.append(len(checked)), check(s, checked))
    )
    drills = [
        {"op": "extrude", "id": f"d{r}", "profile": {"kind": "circle", "radius": r}, "distance": 90}
        for r in (1, 2)
    ]
    cuts = [
        {"op": "cut", "id": "first", "target": "box", "tools": ["d1"]},
        {"op": "cut", "id": "last", "target": "first", "tools": ["d2"]},
    ]
    solids(box(), *drills, *cuts)
    assert seen == [0, 0, 0, 1, 0]


def test_thin_curved_panel():
    """A 1 mm panel of 1 m radius with a hole; the point check still sees both of its sides."""
    from build123d import Box, Cylinder, Pos, Rot

    from ves.cad.kernel import _boolean, _check_boolean, _solid_volume, check_solids, exact_bounds

    def cut(target, tool):
        step = SimpleNamespace(op="cut", target="a", tools=["b"])
        return _boolean(step, {"a": target, "b": [tool]})

    # A quarter ring from 45 to 135 degrees.
    block = [(Rot(0, 0, 45) * Pos(1000, 1000, 0) * Box(2000, 2000, 500)).solid()]
    step = SimpleNamespace(op="intersect", target="a", tools=["b"])
    wedge = _boolean(step, {"a": block, "b": [Cylinder(1000, 600).solid()]})
    panel = cut(wedge, Cylinder(999, 700).solid())
    check_solids(panel)
    assert _solid_volume(panel[0]) == pytest.approx(math.pi / 4 * 1999 * 500, rel=1e-9)
    low, high = exact_bounds(panel[0])
    side = 1000 * math.sqrt(0.5)
    assert [*low, *high] == pytest.approx(
        [-side, 999 / 1000 * side, -250, side, 1000, 250], abs=1e-6
    )

    drill = (Pos(0, 1000, 0) * Rot(90, 0, 0) * Cylinder(20, 50)).solid()
    holed = cut(panel, drill)
    check_solids(holed, panel)
    assert _solid_volume(panel[0]) - _solid_volume(holed[0]) == pytest.approx(
        400 * math.pi, rel=1e-3
    )
    with pytest.raises(CadError, match="disagrees"):
        _check_boolean("cut", panel, [drill], panel)


def test_good_cuts_in_a_ruled_loft_are_not_refused():
    """Rays that started at a point beside the skin missed the skin, so every cut here failed."""
    from build123d import Box, Pos

    from ves.cad.kernel import _check_boolean, _combine, _solid_volume

    rings = (
        ((800, 0), (325, 450), (-350, 485), (-850, 0), (-310, -430), (380, -527)),
        ((700, 0), (440, 610), (-320, 443), (-720, 0), (-415, -575), (345, -478)),
        ((860, 0), (350, 485), (-405, 561), (-640, 0), (-370, -513), (440, -610)),
    )
    sections = [
        {
            "profile": {"kind": "polygon", "points": ring},
            "placement": {"translation_mm": (0, 0, 1200 * i), "rotation_xyzw": (0, 0, 0, 1)},
        }
        for i, ring in enumerate(rings)
    ]
    body = solids({"op": "loft", "id": "body", "ruled": True, "sections": sections})[0]
    for x, z in ((600, 500), (450, 900), (250, 1300)):
        tool = (Pos(x, 0, z) * Box(500, 700, 300)).solid()
        parts = {op: _combine(op, [body], [tool]) for op in ("cut", "intersect")}
        for op, result in parts.items():
            assert _check_boolean(op, [body], [tool], result)
        total = sum(_solid_volume(s) for result in parts.values() for s in result)
        assert total == pytest.approx(_solid_volume(body), rel=1e-8)


def test_small_wrong_hole_in_a_large_plate_is_found():
    from build123d import Box, Pos

    from ves.cad.kernel import _check_boolean, _combine

    plate, tool = Box(2000, 1000, 100).solid(), moved_box((50, 50, 200), (700, 200, 0))
    right = _combine("cut", [plate], [tool])
    _check_boolean("cut", [plate], [tool], right)
    for size, x in ((20, -900), (40, 0), (80, 500)):
        wrong = _combine("cut", right, [(Pos(x, -300, 10) * Box(size, size, size)).solid()])
        with pytest.raises(CadError) as caught:
            _check_boolean("cut", [plate], [tool], wrong)
        assert caught.value.code == "boolean_mismatch"


@pytest.mark.parametrize(("a", "b", "h"), [(3, 1, 5), (40, 25, 7), (9, 8, 2)])
def test_elliptical_volume_is_exact(a, b, h):
    from ves.cad.kernel import measure

    profile = {"kind": "ellipse", "x_radius": a, "y_radius": b}
    step = {"op": "extrude", "id": "e", "profile": profile, "distance": h}
    found = measure(solids(step)[0])
    assert found["volume_mm3"] == pytest.approx(PI * a * b * h, rel=1e-9)
    turns = [2 * PI * i / 10_000 for i in range(10_000)]  # the way round, by the trapezoidal rule
    around = sum(math.hypot(a * math.sin(t), b * math.cos(t)) for t in turns) * 2 * PI / 10_000
    assert found["area_mm2"] == pytest.approx(2 * PI * a * b + around * h, rel=1e-9)


def moved_box(size, by):
    from build123d import Box, Pos

    return (Pos(*by) * Box(*size)).solid()


def test_fillet_and_chamfer_on_selected_edges():
    region = {"minimum_mm": (-20, -20, 0), "maximum_mm": (20, 20, 30), "curve": "line"}
    base = box(size=(20, 20, 30))
    corner = {"minimum_mm": (10, 10, 0), "maximum_mm": (10, 10, 30), "expected_count": 1}
    for op, removed in (("fillet", (1 - PI / 4) * 9), ("chamfer", 4.5)):
        step = {"op": op, "id": "t", "target": "box", "size": 3, "edges": corner}
        assert volume(base, step) == pytest.approx(12000 - removed * 30)
    step = {"op": "fillet", "id": "t", "target": "box", "size": 3}
    text = fails("edge_selection", base, {**step, "edges": {**region, "expected_count": 4}})
    assert text == "Selected 12 edges; expected 4"
    fails("kernel_error", base, {**step, "size": 25, "edges": corner}, step_id="t")


def rounded(radius, shape, choose=lambda edge: True):
    from ves.cad.kernel import _round_edges, check_solids

    result, sharpest = _round_edges(radius, shape, [e for e in shape.edges() if choose(e)])
    check_solids(result)
    return result, sharpest


def test_right_rounds_pass_the_check_and_corners_are_measured():
    from build123d import Box, Cylinder, GeomType, Pos, Rot

    assert rounded(3, Box(20, 20, 20).solid())[1] == pytest.approx(3, rel=1e-6)
    # At the foot of a pin the round is sharper around the pin than its own radius.
    pin = (Box(40, 40, 10) + Pos(0, 0, 15) * Cylinder(2, 20)).solid()
    foot = rounded(5, pin, lambda e: e.geom_type == GeomType.CIRCLE and e.center().Z < 6)
    assert foot[1] is None
    # Here the kernel only approximates the round: its curvature is up to 5% off.
    slanted = (Box(40, 40, 10) - Rot(35, 0, 0) * Cylinder(6, 60)).solid()
    rounded(3, slanted, lambda e: e.geom_type != GeomType.LINE)
    pipes = (Cylinder(10, 60) + Rot(90, 0, 0) * Cylinder(7, 60)).solid()
    rounded(3, pipes, lambda e: e.geom_type not in (GeomType.LINE, GeomType.CIRCLE))


def test_round_that_ends_in_a_crumpled_patch_is_refused():
    from build123d import Box, Pos, Rot

    block = Pos(7.28, 9.89, 0.47) * Rot(11.78, 18.52, 5.11) * Box(36.89, 22.84, 32.38)
    part = (Box(40, 30, 20) + block).solid()
    with pytest.raises(CadError) as caught:
        rounded(1.5, part, lambda e: math.dist(tuple(e.center()), (13.39, -4.31, 12.86)) < 0.02)
    assert caught.value.code == "wrong_round"


def test_round_with_another_radius_is_noticed():
    from build123d import Box, GeomType

    from ves.cad.kernel import ROUND_TOLERANCE, _round_miss, _round_places

    part = Box(20, 20, 20).solid()
    edge = part.edges()[0]
    sides = [f for f in part.faces() if any(e.is_same(edge) for e in f.edges())]
    for radius, right in ((2.0, True), (2.2, False), (1.8, False)):
        faces = part.fillet(radius, [edge]).faces().filter_by(GeomType.CYLINDER)
        places = [place for face in faces for place in _round_places(face)]
        assert len(places) == 36
        worst = max(_round_miss(2, place, [sides]) for place in places)
        assert (worst <= ROUND_TOLERANCE) == right


def split_edge(shape, edge):
    """The same solid, with the edge cut into two halves that join smoothly."""
    from build123d import Shape, Wire
    from OCP.BRepTools import BRepTools_ReShape
    from OCP.ShapeFix import ShapeFix_Shape

    swap = BRepTools_ReShape()
    swap.Replace(edge.wrapped, Wire([edge.trim(0, 0.5), edge.trim(0.5, 1)]).wrapped)
    fix = ShapeFix_Shape(swap.Apply(shape.wrapped))
    fix.Perform()
    (solid,) = Shape.cast(fix.Shape()).solids()
    assert solid.is_valid and len(solid.edges()) == len(shape.edges()) + 1
    halves = [e for e in solid.edges() if edge.distance_to(e.center()) < 1e-3]
    return solid, [e for e in halves if abs(e.length - edge.length / 2) < 1e-3]


def test_round_is_checked_along_every_edge_it_runs_on():
    """The kernel carries a round on along smooth joins, past the edges that were chosen."""
    from build123d import Box, Pos, Rot

    block = Pos(7.28, 9.89, 0.47) * Rot(11.78, 18.52, 5.11) * Box(36.89, 22.84, 32.38)
    whole = (Box(40, 30, 20) + block).solid()
    bad = min(whole.edges(), key=lambda e: math.dist(tuple(e.center()), (13.39, -4.31, 12.86)))
    part, halves = split_edge(whole, bad)
    assert len(halves) == 2
    for half in halves:  # the crumpled patch lies at the end of only one of them
        with pytest.raises(CadError) as caught:
            rounded(1.5, part, half.is_same)
        assert caught.value.code == "wrong_round"


def test_round_whose_face_belongs_to_the_next_edge_is_measured(monkeypatch):
    from build123d import Box, Cylinder, GeomType, Pos, Rot
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet

    from ves.cad import kernel

    hole = Pos(2, 1, 6) * Rot(0, 30, 0) * Cylinder(3.5, 90)
    whole = (Pos(0, 0, 6) * Box(40, 30, 12) - hole).solid()
    rim = next(e for e in whole.edges() if e.geom_type == GeomType.ELLIPSE and e.center().Z > 6)
    part, halves = split_edge(whole, rim)

    def faces(edge):
        builder = BRepFilletAPI_MakeFillet(part.wrapped)
        builder.Add(0.7, edge.wrapped)
        builder.Build()
        return len(list(builder.Generated(edge.wrapped)))

    assert sorted(faces(half) for half in halves) == [0, 1]
    for share, right in ((1, True), (0.9, False), (1.1, False)):

        class Scaled(BRepFilletAPI_MakeFillet):
            def Add(self, radius, edge, share=share):
                super().Add(radius * share, edge)

        monkeypatch.setattr(kernel, "BRepFilletAPI_MakeFillet", Scaled)
        for half in halves:
            if right:
                rounded(0.7, part, half.is_same)
                continue
            with pytest.raises(CadError) as caught:
                rounded(0.7, part, half.is_same)
            assert caught.value.code == "wrong_round"


def crease_skin(inset=0) -> dict:
    """An invented body side along x, whose crease at z = 600 fades out towards the back."""
    sections = []
    slopes = [math.tan(math.radians(angle / 2)) for angle in (25, 25, 20, 10, 3, 0, 0)]
    for x, slope in zip(range(-1500, 1501, 500), slopes, strict=True):

        def at(z, slope=slope):
            return (850 - inset - (z - 600) ** 2 / 9000 - slope * abs(z - 600), z)

        low, high = 200 + inset, 1200 - inset
        lower = [at(low + (600 - low) * i / 4) for i in range(5)]
        upper = [at(600 + (high - 600) * i / 4) for i in range(5)]
        segments = [
            {"kind": "line", "to": lower[0]},
            {"kind": "spline", "through": lower[1:-1], "to": lower[-1]},
            {"kind": "spline", "through": upper[1:-1], "to": upper[-1]},
            {"kind": "line", "to": (0, high)},
            {"kind": "line", "to": (0, low)},
        ]
        place = {"translation_mm": (x, 0, 0), "rotation_xyzw": (0.5, 0.5, 0.5, 0.5)}
        profile = {"kind": "curve", "start": (0, low), "segments": segments}
        sections.append({"profile": profile, "placement": place})
    return {"op": "loft", "id": "skin", "sections": sections}


def door_steps() -> list[dict]:
    x0, x1, z0, z1, r = -518, 478, 302, 1048, 78
    k = r * (1 - H)
    segments = [
        {"kind": "line", "to": (x1 - r, z0)},
        {"kind": "arc", "through": (x1 - k, z0 + k), "to": (x1, z0 + r)},
        {"kind": "line", "to": (x1, z1 - r)},
        {"kind": "arc", "through": (x1 - k, z1 - k), "to": (x1 - r, z1)},
        {"kind": "line", "to": (x0 + r, z1)},
        {"kind": "arc", "through": (x0 + k, z1 - k), "to": (x0, z1 - r)},
        {"kind": "line", "to": (x0, z0 + r)},
        {"kind": "arc", "through": (x0 + k, z0 + k), "to": (x0 + r, z0)},
    ]
    panel = {
        "op": "extrude",
        "id": "panel",
        "profile": {"kind": "curve", "start": (x0 + r, z0), "segments": segments},
        "distance": 1300,
        "placement": {"translation_mm": (0, 1200, 0), "rotation_xyzw": (H, 0, 0, H)},
    }
    return [
        crease_skin(),
        panel,
        {"op": "intersect", "id": "door", "target": "skin", "tools": ["panel"]},
    ]


def test_crumpled_corner_is_reported(tmp_path):
    """Where a crease runs into a rounded rim, the kernel's corner patch is crumpled."""
    region = {"minimum_mm": (-700, 400, 250), "maximum_mm": (700, 1000, 1100)}
    rim = {"op": "fillet", "id": "rim", "target": "door", "size": 2}
    rim["edges"] = {**region, "expected_count": 11}
    result = run_recipe(load_recipe(recipe(*door_steps(), rim)), tmp_path / "door")
    (found,) = result.report.rounds
    assert (found.step, found.radius_mm) == ("rim", 2)
    assert found.sharpest_corner_mm < 0.2


def test_edges_chosen_by_the_skins_they_lie_on():
    """A box region alone also takes the crease; the rim is where panel and skin meet."""
    region = {"minimum_mm": (-700, 400, 250), "maximum_mm": (700, 1000, 1100)}
    rim = {"op": "fillet", "id": "rim", "target": "door", "size": 1}
    fails("edge_selection", *door_steps(), {**rim, "edges": {**region, "expected_count": 10}})
    edges = {**region, "expected_count": 10, "on": ["panel", "skin"]}
    assert len(solids(*door_steps(), {**rim, "edges": edges})) == 1


def recess(name="press", target="box", size=(20, 10), depth=3, **changes) -> dict:
    """Into the top of a box that is 10 mm high."""
    return {
        "op": "recess",
        "id": name,
        "target": target,
        "profile": {"kind": "rectangle", "width": size[0], "height": size[1]},
        "placement": {"translation_mm": (0, 0, 10), "rotation_xyzw": (1, 0, 0, 0)},
        "depth": depth,
        **changes,
    }


def test_recess_has_the_stated_size_depth_and_wall_angle():
    block = box(size=(40, 30, 10))
    assert volume(block, recess()) == pytest.approx(12000 - 600, rel=1e-9)
    # The outline has its size in the plane of the placement, here the top of the block.
    lean = math.radians(60)
    inset = 3 / math.tan(lean)

    def area(z):
        return (20 - 2 * z * inset / 3) * (10 - 2 * z * inset / 3)

    leaning = volume(block, recess(wall_angle_rad=lean))
    assert leaning == pytest.approx(12000 - simpson(area, 0, 3), rel=1e-9)
    # Where the plane of the outline lies matters only for leaning walls.
    deeper = {"translation_mm": (0, 0, 4), "rotation_xyzw": (1, 0, 0, 0)}
    assert volume(block, recess(placement=deeper)) == pytest.approx(11400, rel=1e-9)


def test_recess_rounds_its_rim_and_foot():
    circle = {"kind": "circle", "radius": 8}
    step = recess(profile=circle, rim_radius=1, foot_radius=0.5)

    def ring_volume(r, out):
        """The corner between a square and its quarter circle, turned about the axis (Pappus)."""
        area = (1 - PI / 4) * r * r
        centroid = r * (1 / 6) / (1 - PI / 4)  # from the far side; the sharp edge is at r
        return area * 2 * PI * (8 + out * (r - centroid))

    expected = 12000 - PI * 64 * 3 - ring_volume(1, 1) + ring_volume(0.5, -1)
    assert volume(box(size=(40, 30, 10)), step) == pytest.approx(expected, rel=1e-7)


def test_two_recesses_make_the_stepped_frame_of_an_opening(tmp_path):
    """A return, a flat flange and a second return, across the crease of a curved skin."""

    def frame(name, target, inset, depth):
        w, h, r = 250 - inset, 150 - inset, 60 - inset
        k = r * (1 - H)
        corners = [(1, -1), (1, 1), (-1, 1), (-1, -1)]
        segments = []
        for index, (a, b) in enumerate(corners):
            along = [(a * (w - r), b * h), (a * w, b * (h - r))]
            first, last = along if index % 2 == 0 else along[::-1]
            segments.append({"kind": "line", "to": first})
            middle = (a * (w - k), b * (h - k))
            segments.append({"kind": "arc", "through": middle, "to": last})
        profile = {"kind": "curve", "start": segments[-1]["to"], "segments": segments}
        at = {"translation_mm": (0, 850, 650), "rotation_xyzw": (H, 0, 0, H)}
        changes = {"profile": profile, "placement": at}
        return recess(name, target, depth=depth, **changes)

    def area(inset):
        r = 60 - inset
        return (500 - 2 * inset) * (300 - 2 * inset) - (4 - PI) * r * r

    steps = (crease_skin(), frame("flange", "skin", 0, 8), frame("frame", "flange", 20, 18))
    result = run_recipe(load_recipe(recipe(*steps)), tmp_path / "frame", timeout_s=600)
    removed = volume(crease_skin()) - result.report.measured.volume_mm3
    assert removed == pytest.approx(8 * area(0) + 18 * area(20), rel=1e-5)
    first, second = result.report.recesses
    assert (first.step, first.depth_mm, second.step, second.depth_mm) == ("flange", 8, "frame", 18)
    # Straight in is 8 mm; square to the skin, which leans here, it is a little less.
    assert 0.1 < first.steepest_slant_rad < 0.3
    assert first.square_depth_mm == pytest.approx(8 * math.cos(first.steepest_slant_rad))


def creased_bar(radius, *heights) -> dict:
    """A square bar, 80 by 80 in its sections of height 40, with one bevel that meets a side."""
    sections = []
    for index, height in enumerate(heights):
        points = [(80, 0), (80, 40), None, (40, 40 + height), (0, 40 + height), (0, 0)]
        segments = [
            {"kind": "line", "to": p} if p else {"kind": "corner", "radius": radius} for p in points
        ]
        profile = {"kind": "curve", "start": (0, 0), "segments": segments}
        place = {"translation_mm": (0, 0, 100 * index)}
        sections.append({"profile": profile, "placement": place})
    return {"op": "loft", "id": "bar", "sections": sections}


def rounded_crease_skin(*creases) -> dict:
    """An invented skin along x. Each crease has a height, an angle and a radius per section."""
    sections = []
    for i, x in enumerate(range(-1500, 1501, 500)):
        own = [(height[i], angle[i], radius[i]) for height, angle, radius in creases]

        def at(z, own=own):
            fold = sum(math.tan(math.radians(a / 2)) * abs(z - h) for h, a, _ in own)
            return 850 - (z - 650) ** 2 / 9000 - fold, z

        stops = [200, *(height for height, _, _ in own), 1200]
        segments = [{"kind": "line", "to": at(200)}]
        for k, (low, high) in enumerate(zip(stops, stops[1:], strict=False)):
            if k:
                segments.append({"kind": "corner", "radius": own[k - 1][2]})
            points = [at(low + (high - low) * j / 4) for j in range(1, 5)]
            segments.append({"kind": "spline", "through": points[:-1], "to": points[-1]})
        segments += [{"kind": "line", "to": (0, 1200)}, {"kind": "line", "to": (0, 200)}]
        place = {"translation_mm": (x, 0, 0), "rotation_xyzw": (0.5, 0.5, 0.5, 0.5)}
        profile = {"kind": "curve", "start": (0, 200), "segments": segments}
        sections.append({"profile": profile, "placement": place})
    return {"op": "loft", "id": "skin", "sections": sections}


FADING = ([600] * 7, [25, 25, 20, 10, 3, 0, 0], [20, 20, 25, 50, 150, 1500, 1500])
STARTING = (
    [860, 860, 850, 840, 830, 820, 820],
    [0, 0, 3.4, 11.4, 17, 17, 17],
    [1500, 1500, 150, 40, 30, 30, 30],
)


def test_corner_takes_the_material_of_a_round_away():
    from ves.cad import kernel

    turn = math.radians(45)
    corner = 10**2 * (math.tan(turn / 2) - turn / 2)
    sharp = 200 * (80 * 80 - 40 * 40 / 2)
    # The kernel's quick volume is 0.2% off here, five times what the round takes away.
    removed = sharp - kernel._volume(solids(creased_bar(10, 40, 40, 40)))
    assert removed == pytest.approx(200 * corner, rel=1e-3)


def test_creases_with_a_radius_leave_one_smooth_skin(tmp_path):
    """One crease fades out along the skin while another begins."""
    step = rounded_crease_skin(([500] * 7, *FADING[1:]), STARTING)
    result = run_recipe(load_recipe(recipe(step)), tmp_path / "skin")
    assert result.report.measured.faces == 6
    first, second = result.report.creases
    assert (first.crease, first.asked_mm, second.crease, second.asked_mm) == (0, 20, 1, 30)
    assert 16 < first.sharpest_mm < 20.5
    assert 15 < second.sharpest_mm < 30.5
    # A crease that has no angle anywhere has no radius to report.
    flat = rounded_crease_skin(([600] * 7, [0] * 7, [20] * 7))
    assert run_recipe(load_recipe(recipe(flat)), tmp_path / "flat").report.creases == []


def test_crease_that_misses_its_radius_is_refused(monkeypatch):
    from ves.cad import kernel

    fails("invalid_profile", creased_bar(200, 40, 40))
    # Moving far within a short distance bends the skin on its own.
    heights = [600, 600, 600, 500, 700, 700, 700]
    message = fails("wrong_round", rounded_crease_skin((heights, [40] * 7, [20] * 7)))
    assert "asked for 20 mm" in message
    # The same radius all along a crease that fades out narrows between the sections.
    constant = rounded_crease_skin((*FADING[:2], [20] * 7))
    assert len(solids(constant)) == 1
    monkeypatch.setattr(kernel, "CREASE_SHARPEST", 0.7)
    assert "narrows to a radius" in fails("wrong_round", constant)


def bead(*segments, target="skin", at=(0, 850, 850), turn=(H, 0, 0, H), **changes) -> dict:
    """A ridge 24 mm wide and 5 mm high on the left side of a body."""
    return {
        "op": "bead",
        "id": "rib",
        "target": target,
        "line": {"start": (-140, 0), "segments": segments or [{"kind": "line", "to": (140, 0)}]},
        "placement": {"translation_mm": at, "rotation_xyzw": turn},
        "direction": "out",
        "width": 24,
        "height": 5,
        "wall_angle_rad": PI / 3,
        **changes,
    }


def crease_line(*segments, target="skin", at=(0, 850, 850), **changes) -> dict:
    """A crease 5 mm deep in the left side of a body, hollow on the upper side of the line."""
    return {
        "op": "crease_line",
        "id": "crease",
        "target": target,
        "line": {"start": (-140, 0), "segments": segments or [{"kind": "line", "to": (140, 0)}]},
        "placement": {"translation_mm": at, "rotation_xyzw": (H, 0, 0, H)},
        "side": "right",
        "depth": 5,
        "steep_width": 15,
        "run_out_width": 40,
        "fade_length": 60,
        **changes,
    }


def bead_volume(length, width=24, height=5, wall=PI / 3) -> float:
    def area(z):
        w = width - 2 * z / math.tan(wall)
        return length * w + PI / 4 * w * w

    return simpson(area, 0, height)


def test_bead_on_a_flat_face_has_the_stated_shape():
    block = box("skin", (400, 100, 30))
    top = {"at": (0, 0, 30), "turn": (1, 0, 0, 0)}
    for way, sign in (("out", 1), ("in", -1)):
        made = volume(block, bead(**top, direction=way))
        assert made - 1_200_000 == pytest.approx(sign * bead_volume(280), rel=1e-5)
    upright = volume(block, bead(**top, wall_angle_rad=PI / 2))
    assert upright - 1_200_000 == pytest.approx(bead_volume(280, wall=PI / 2), rel=1e-5)
    # Its length and width are measured at the skin, round ends included.
    (part,) = solids(block, bead(**top))
    foot = [e for e in part.edges() if abs(e.center().Z - 30) < 1e-3 and e.length < 300]
    spots = [e.position_at(s / 20) for e in foot for s in range(21)]
    ends = [p for p in spots if abs(p.X) < 160 and abs(p.Y) < 20]
    assert max(p.X for p in ends) == pytest.approx(152, abs=1e-3)
    assert max(p.Y for p in ends) == pytest.approx(12, abs=1e-3)


@pytest.mark.parametrize("way", ["out", "in"])
def test_rounded_bead_follows_a_curved_skin(way, tmp_path):
    """A line with a bend, on a skin that leans and curves, with both edges rounded."""
    s, c = math.sin(PI / 6), math.cos(PI / 6)
    segments = [
        {"kind": "line", "to": (0, 0)},
        {
            "kind": "arc",
            "through": (100 * math.sin(PI / 12), 100 - 100 * math.cos(PI / 12)),
            "to": (100 * s, 100 - 100 * c),
        },
        {"kind": "line", "to": (100 * s + 50 * c, 100 - 100 * c + 50 * s)},
    ]
    step = bead(*segments, direction=way, top_radius=1.5, skin_radius=1.5)
    skin = rounded_crease_skin(FADING)
    result = run_recipe(load_recipe(recipe(skin, step)), tmp_path / "rib", timeout_s=600)
    (found,) = result.report.beads
    assert (found.direction, found.height_mm) == (way, 5)
    assert found.top_width_mm == pytest.approx(24 - 10 / math.tan(PI / 3))
    assert 0.1 < found.steepest_slant_rad < 0.3
    assert result.report.measured.faces == 31


def test_bead_that_does_not_fit_is_refused_with_the_value_to_change():
    block = box("skin", (400, 100, 30))
    top = {"at": (0, 0, 30), "turn": (1, 0, 0, 0)}

    def refused(*segments, **changes):
        return fails("invalid_bead", block, bead(*segments, **{**top, **changes}))

    message = refused(width=5)
    assert "width of more than 5.87 mm" in message and "height of less than 4.24 mm" in message
    assert "only 30.00 mm there" in refused(direction="in", height=30, wall_angle_rad=PI / 2)
    assert "Make the line shorter" in refused({"kind": "line", "to": (195, 0)})
    corner = [{"kind": "line", "to": p} for p in ((0, 0), (0, 30))]
    assert "corner after segment 0" in refused(*corner)
    arc = {"kind": "arc", "through": (10, 10), "to": (0, 20)}
    assert "of itself" in refused({"kind": "line", "to": (0, 0)}, arc)
    # The advice is a value that works.
    message = refused(top_radius=6, skin_radius=6)
    limit = float(message.split("together should stay below ")[1].split(" mm")[0])
    fitting = {"top_radius": 0.49 * limit, "skin_radius": 0.49 * limit}
    assert len(solids(block, bead(**top, **fitting))) == 1
    crossing = bead(at=(0, 850, 600))
    assert "crosses an edge of the skin" in fails("invalid_bead", crease_skin(), crossing)
    wall = box("wall", (10, 100, 40))
    joined = {"op": "union", "id": "both", "target": "skin", "tools": ["wall"]}
    fails("invalid_bead", block, wall, joined, bead(target="both", **top))


def test_bead_of_the_wrong_size_is_refused(monkeypatch):
    from ves.cad import kernel

    combine = kernel._combine

    def short(kind, first, second, fuzzy=0):
        moved = [s.scale(0.9) for s in second] if kind == "union" else second
        return combine(kind, first, moved, fuzzy)

    monkeypatch.setattr(kernel, "_combine", short)
    monkeypatch.setattr(kernel, "_check_boolean", lambda *_: True)
    top = {"at": (0, 0, 30), "turn": (1, 0, 0, 0)}
    fails("boolean_mismatch", box("skin", (400, 100, 30)), bead(**top))


def test_recess_that_does_not_fit_is_refused_with_the_reason():
    block = box(size=(40, 30, 10))
    assert "only 10.00 mm" in fails("invalid_recess", block, recess(depth=10), step_id="press")
    assert "past the edge" in fails("invalid_recess", block, recess(size=(50, 10)))
    assert "closed rim" in fails("invalid_recess", block, recess(size=(40, 10)))
    assert "meet above" in fails("invalid_recess", block, recess(size=(3, 3), wall_angle_rad=0.5))
    rounds = recess(rim_radius=2, foot_radius=2)
    assert "nothing of a wall" in fails("invalid_recess", block, rounds)
    assert "does not fit" in fails("invalid_recess", block, recess(foot_radius=6))
    assert "exactly one solid" in fails(
        "invalid_target",
        block,
        box("far", at=(100, 0, 0)),
        {"op": "union", "id": "two", "target": "box", "tools": ["far"]},
        recess(target="two"),
    )


def test_recess_that_takes_the_wrong_amount_is_refused(monkeypatch):
    """A Boolean can return a valid solid of the wrong size, so the depth is measured apart."""
    from build123d import Plane, Solid

    from ves.cad import kernel

    combine = kernel._combine

    def lazy(op, target, tools, fuzzy=0):
        same = abs(target[0].volume - 12000) < 1
        return target if same else combine(op, target, tools, fuzzy)

    monkeypatch.setattr(kernel, "_combine", lazy)
    monkeypatch.setattr(kernel, "_check_boolean", lambda *_: True)
    message = fails("boolean_mismatch", box(size=(40, 30, 10)), recess(), step_id="press")
    assert "0.000 mm deep" in message and "expected 3.000 mm" in message

    def faulty(part):
        def cut(op, target, tools, fuzzy=0):
            result = combine(op, target, tools)
            if abs(target[0].volume - 12000) < 1:  # the cut into the part, not the cutter
                result = combine("cut", result, [part])
            return result

        monkeypatch.setattr(kernel, "_combine", cut)
        return fails("boolean_mismatch", box(size=(40, 30, 10)), recess(), step_id="press")

    assert "3.010 mm deep" in faulty(Solid.make_box(20, 10, 1, Plane((-10, -5, 6.99))))
    # A strip of 0.1 mm beside the wall, outside the outline.
    assert "expected 0.000 mm" in faulty(Solid.make_box(0.1, 10, 3, Plane((10, -5, 7))))


def test_recess_does_not_open_into_a_hole_between_the_measured_lines():
    block = box(size=(40, 30, 10))
    for bottom, height in ((-1, 12), (-1, 9.5)):  # all the way through, and blind from behind
        pin = {
            "op": "extrude",
            "id": "pin",
            "profile": {"kind": "circle", "radius": 0.05},
            "distance": height,
            "placement": {"translation_mm": (1.3, 0.7, bottom)},
        }
        holed = {"op": "cut", "id": "holed", "target": "box", "tools": ["pin"]}
        for angle in (PI / 2, 1.2):
            step = recess(target="holed", wall_angle_rad=angle)
            assert "floor opens into a hole" in fails("invalid_recess", block, pin, holed, step)


def test_recess_names_a_plane_that_is_too_far_away_and_a_shared_wall():
    block = box(size=(40, 30, 10))
    far = {"translation_mm": (0, 0, 40), "rotation_xyzw": (1, 0, 0, 0)}
    step = recess(wall_angle_rad=1.2, placement=far)
    assert "Put the plane at the skin" in fails("invalid_recess", block, step)
    beside = {"translation_mm": (5, 0, 10), "rotation_xyzw": (1, 0, 0, 0)}
    second = recess("second", "press", (10, 6), 2, placement=beside)
    message = fails("invalid_recess", block, recess(depth=2), second, step_id="second")
    assert "a wall that is already there" in message


def vehicle_sized_body() -> list[dict]:
    """Two crossed lofts, about 4.6 by 1.8 by 1.3 m, with invented sizes."""

    def closed(a, b, power, middle=0, count=32):
        def bend(value):
            return math.copysign(abs(value) ** (2 / power), value)

        turns = [2 * PI * i / count + PI / 4 for i in range(count)]
        ring = [(a * bend(math.cos(t)), middle + b * bend(math.sin(t))) for t in turns]
        segments = []
        for first in range(0, count, count // 4):
            run = [ring[(first + i) % count] for i in range(1, count // 4 + 1)]
            segments.append({"kind": "spline", "through": run[:-1], "to": run[-1]})
        return {"kind": "curve", "start": ring[0], "segments": segments}

    def loft(name, turn, axis, *sizes):
        sections = []
        for at, a, b, power in sizes:
            shift = [0, 0, 0]
            shift[axis] = at
            place = {"translation_mm": shift, "rotation_xyzw": turn}
            sections.append({"profile": closed(a, b, power, 700), "placement": place})
        return {"op": "loft", "id": name, "sections": sections}

    widths = [(-2400, 800), (-1600, 890), (0, 905), (1600, 880), (2400, 780)]
    across = loft("across", (0.5, 0.5, 0.5, 0.5), 0, *((x, w, 900, 3.2) for x, w in widths))
    lengths = [(-1000, 2250, 620), (0, 2320, 650), (1000, 2250, 620)]
    along = loft("along", (H, 0, 0, H), 1, *((y, a, b, 3) for y, a, b in lengths))
    outline = closed(750, 350, 4, count=48)
    at = {"translation_mm": (0, 905, 750), "rotation_xyzw": (H, 0, 0, H)}
    return [
        across,
        along,
        {"op": "intersect", "id": "body", "target": "across", "tools": ["along"]},
        recess("field", "body", depth=15, profile=outline, placement=at),
    ]


def test_recess_in_a_body_as_large_as_a_vehicle():
    """Volumes of such a body are off by more than the recess may be."""
    notes = {}
    from ves.cad.kernel import evaluate

    (part,) = evaluate(load_recipe(recipe(*vehicle_sized_body())), notes)
    assert part.volume > 5e9
    assert [found["depth_mm"] for found in notes["recesses"]] == [15]


def test_kernel_failures_name_the_step_and_reason():
    axis = {"direction": (0, 1, 0)}
    turn = {"op": "revolve", "id": "r", "profile": SQUARE, "axis": axis}
    assert "crosses the revolve axis" in fails("invalid_axis", turn, step_id="r")
    off_plane = {**turn, "axis": {"direction": (0, 0, 1)}}
    assert "profile plane" in fails("invalid_axis", off_plane)
    a, far = box("a"), box("far", at=(100, 0, 0))
    fails("no_effect", a, far, {"op": "cut", "id": "c", "target": "a", "tools": ["far"]})
    fails("empty_result", a, far, {"op": "intersect", "id": "c", "target": "a", "tools": ["far"]})
    big = box("big", size=(50, 50, 50), at=(0, 0, -10))
    fails("empty_result", a, big, {"op": "cut", "id": "c", "target": "a", "tools": ["big"]})
    joined = {"op": "union", "id": "u", "target": "a", "tools": ["far"]}
    assert "2 solids; expected 1" in fails("solid_count", a, far, joined)
    assert volume(a, far, joined, expected_solids=2) == pytest.approx(2000)


def test_cut_tool_that_the_kernel_ignores_is_refused():
    """The kernel's cut misses this shallow contact of a ball and a ring, whatever else it cuts."""
    circle = {"kind": "circle", "radius": 3, "center": [10, 0]}
    upright = {"rotation_xyzw": [math.sqrt(0.5), 0, 0, math.sqrt(0.5)]}
    axis = {"direction": [0, 0, 1]}
    ring = {"op": "revolve", "id": "ring", "profile": circle, "placement": upright, "axis": axis}
    half = {
        "kind": "curve",
        "start": [0, -4],
        "segments": [
            {"kind": "arc", "through": [4, 0], "to": [0, 4]},
            {"kind": "line", "to": [0, -4]},
        ],
    }
    ball = {"op": "revolve", "id": "ball", "profile": half, "placement": upright, "axis": axis}
    at = {"translation_mm": [10.04, 0, 6.98]}
    placed = {"op": "place", "id": "placed", "target": "ball", "transform": at}
    block = box("block", (4, 4, 20), (-10, 0, -10))
    cut = {"op": "cut", "id": "c", "target": "ring", "tools": ["block", "placed"]}
    fails("boolean_mismatch", ring, ball, placed, block, cut, step_id="c")


def test_each_cut_tool_must_take_material_away(monkeypatch):
    """A Boolean that drops one tool is caught even where the sample points miss it."""
    from ves.cad import kernel

    steps = [
        box("a", (100, 100, 10)),
        box("b", (5, 5, 20), (-20, 0, -5)),
        box("c", (5, 5, 20), (20, 0, -5)),
        {"op": "cut", "id": "d", "target": "a", "tools": ["b", "c"]},
    ]
    assert volume(*steps) == pytest.approx(100_000 - 500)
    combine = kernel._combine
    monkeypatch.setattr(kernel, "_combine", lambda op, a, b, _=0: combine(op, a, b[:1]))
    monkeypatch.setattr(kernel, "_check_boolean", lambda *_: True)
    assert "left material" in fails("boolean_mismatch", *steps, step_id="d")


def test_tool_covered_by_the_other_tools_still_counts():
    small, large = box("small", (4, 4, 30), (0, 0, -5)), box("large", (6, 6, 30), (0, 0, -5))
    cut = {"op": "cut", "id": "c", "target": "a", "tools": ["small", "large"]}
    assert volume(box("a", (20, 20, 10)), small, large, cut) == pytest.approx(4000 - 360)


def test_self_intersections_are_rejected():
    hairpin = {"kind": "spline", "points": [(0, 0, 0), (20, 0, 0), (20, 10, 0), (0, 10, 0)]}
    step = {
        "op": "sweep", "id": "s", "profile": {"kind": "circle", "radius": 8},
        "path": hairpin, "x_axis": (0, 0, 1),
    }  # fmt: skip
    fails("self_intersection", step, step_id="s")
    loop = {
        "kind": "curve", "start": (0, 0),
        "segments": [
            {"kind": "spline", "through": [(20, 20), (20, 0)], "to": (0, 20)},
            {"kind": "line", "to": (0, 0)},
        ],
    }  # fmt: skip
    fails("invalid_profile", {"op": "extrude", "id": "e", "profile": loop, "distance": 5})


def crossing_error(*bodies) -> CadError:
    """The error of a step whose result are these solids."""
    from ves.cad import kernel

    with pytest.raises(CadError) as caught:
        kernel.check_solids(list(bodies))
    assert caught.value.code == "self_intersection"
    return kernel._located(caught.value, "s")


def two_blocks(*move) -> tuple:
    from build123d import Box, Pos

    return Box(10, 10, 10).solid(), (Pos(*move) * Box(10, 10, 10)).solid()


def test_error_says_where_faces_cross(tmp_path):
    """Also after the way out of the worker, which is a process of its own."""
    from ves.cad import kernel

    error = crossing_error(*two_blocks(9, 3, 2))
    assert 1 <= len(error.crossings) <= kernel.MAX_CROSSINGS
    for one, other in error.crossings:
        for low, high in (one, other):  # Whole faces, of one box each.
            sizes = sorted(b - a for a, b in zip(low, high, strict=True))
            assert sizes == pytest.approx([0, 10, 10])
        # The blocks share x from 4 to 5, y from -2 to 5 and z from -3 to 5.
        assert all(max(a, b) < 5.001 for a, b in zip(one[0], other[0], strict=True))
        lowest = [min(a, b) for a, b in zip(one[1], other[1], strict=True)]
        assert all(a > b - 0.001 for a, b in zip(lowest, (4, -2, -3), strict=True))
    assert " between (" in error.message and error.step_id == "s"

    hairpin = {"kind": "spline", "points": [(0, 0, 0), (20, 0, 0), (20, 10, 0), (0, 10, 0)]}
    step = {"op": "sweep", "id": "s", "profile": {"kind": "circle", "radius": 8}}
    with pytest.raises(CadError) as caught:
        run_recipe(recipe({**step, "path": hairpin, "x_axis": (0, 0, 1)}), tmp_path / "bad")
    assert (caught.value.code, caught.value.step_id) == ("self_intersection", "s")
    kept = json.loads((caught.value.evidence / "failure.json").read_text("utf-8"))
    assert kept["message"] == caught.value.message
    assert json.loads(json.dumps(caught.value.crossings)) == kept.get("crossings", [])


def test_crossing_at_a_bare_corner_is_named():
    """A corner has no edge or face to measure. That error took the place of the crossing."""
    error = crossing_error(*two_blocks(10, 10, 10))
    assert error.message.endswith("between (5.0, 5.0, 5.0) and (5.0, 5.0, 5.0) mm")


@pytest.mark.parametrize("name", ["exact_bounds", "_place", "_least_dimension"])
@pytest.mark.parametrize("fault", [CadError("kernel_error", "x"), ValueError("x")])
def test_failing_search_for_the_place_never_changes_the_verdict(name, fault, monkeypatch):
    from ves.cad import kernel

    blocks, right, calls = two_blocks(9, 3, 2), getattr(kernel, name), []
    named = crossing_error(*blocks)

    def fails(*given):
        calls.append(given)
        if len(calls) > late:
            raise fault
        return right(*given)

    monkeypatch.setattr(kernel, name, fails)
    late = 0
    error = crossing_error(*blocks)
    assert (error.code, error.crossings) == ("self_intersection", []) and calls
    assert error.message == "The solid intersects itself or another solid"
    if name != "_least_dimension":  # Only the later pairs are lost.
        calls, late = [], 3
        error = crossing_error(*blocks)
        assert 1 <= len(error.crossings) < len(named.crossings) or name == "_place"
        assert error.message == named.message


def test_second_try_does_not_wait_for_the_place(monkeypatch):
    """The first result crosses at a bare corner, for which the search once raised."""
    from ves.cad import kernel

    combine, searched = kernel._combine, []

    def crosses_first(op, target, tools, fuzzy=0):
        return combine(op, target, tools, fuzzy) if fuzzy else list(two_blocks(10, 10, 10))

    monkeypatch.setattr(kernel, "_combine", crosses_first)
    monkeypatch.setattr(kernel, "_check_boolean", lambda *_: True)
    monkeypatch.setattr(kernel, "_place", searched.append)
    union = {"op": "union", "id": "c", "target": "a", "tools": ["b"]}
    steps = [box("a"), box("b", at=(5, 0, 0)), union]
    notes = {}
    (found,) = kernel.evaluate(load_recipe(recipe(*steps)), notes)
    assert found.volume == pytest.approx(1500)
    assert notes["retries"] == [{"step": "c", "tolerance_mm": 0.01}] and not searched


@pytest.mark.parametrize(
    "boxes",
    [
        [([math.nan] * 3, [math.nan] * 3)] * 2,
        [([-math.inf] * 3, [math.inf] * 3)] * 2,
        [([0.0] * 3, [1.0] * 3), ([2.0] * 3, [3.0] * 3)],  # They do not meet.
    ],
)
def test_boxes_without_a_place_are_left_out(boxes, monkeypatch):
    from ves.cad import kernel

    given = iter(boxes * 1000)
    monkeypatch.setattr(kernel, "exact_bounds", lambda _: next(given))
    error = crossing_error(*two_blocks(9, 3, 2))
    assert (error.code, error.crossings) == ("self_intersection", [])
    assert "between" not in error.message


def test_failed_run_keeps_evidence_and_never_creates_the_output(tmp_path):
    output = tmp_path / "bad"
    bad = recipe({"op": "revolve", "id": "r", "profile": SQUARE, "axis": {"direction": (0, 1, 0)}})
    with pytest.raises(CadError) as caught:
        run_recipe(bad, output)
    error = caught.value
    assert (error.code, error.step_id) == ("invalid_axis", "r")
    assert not output.exists() and list(tmp_path.iterdir()) == [error.evidence]
    assert json.loads((error.evidence / "failure.json").read_text("utf-8"))["code"] == error.code


def test_existing_output_is_never_overwritten(tmp_path):
    (tmp_path / "keep").mkdir()
    with pytest.raises(CadError, match="output_exists"):
        run_recipe(FOLDER / "box.json", tmp_path / "keep")
    assert [p.name for p in tmp_path.iterdir()] == ["keep"]


def test_timeout_and_cancellation_stop_the_worker(tmp_path):
    started = time.monotonic()
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "rim.json", tmp_path / "slow", timeout_s=0.2)
    assert caught.value.code == "timeout"
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "rim.json", tmp_path / "stop", cancelled=lambda: True)
    assert caught.value.code == "cancelled"
    assert time.monotonic() - started < 10
    names = sorted(p.name.rsplit("-", 1)[0] for p in tmp_path.iterdir())
    assert names == ["slow.failed", "stop.failed"]


def test_worker_gets_no_caller_secrets_and_crashes_are_reported(tmp_path, monkeypatch):
    from ves.cad import worker

    seen = {}

    def fake(command, **options):
        seen.update(options["env"])
        return real(
            [command[0], "-c", "import os; print('boom', flush=True); os._exit(9)"], **options
        )

    real = worker.Worker
    monkeypatch.setenv("VES_API_TOKEN", "not-a-real-token")
    monkeypatch.setattr(worker, "Worker", fake)
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "crash")
    assert caught.value.code == "worker_crashed"
    assert "code 9: boom" in caught.value.message
    assert "VES_API_TOKEN" in os.environ and "VES_API_TOKEN" not in seen


def test_parent_rejects_tampered_artifacts(tmp_path, monkeypatch, built):
    from ves.cad import worker

    source = built["box"].output

    def fake(command, **options):
        stage = Path(options["cwd"])
        for name in ("part.step", "part.brep", "report.json"):
            (stage / name).write_bytes((source / name).read_bytes())
        (stage / "part.brep").write_bytes(b"changed")
        return real([command[0], "-c", "pass"], **options)

    real = worker.Worker
    monkeypatch.setattr(worker, "Worker", fake)
    with pytest.raises(CadError, match="part.brep does not match its digest"):
        run_recipe(FOLDER / "box.json", tmp_path / "tampered")


def only_evidence(folder, error):
    """The folder named by the error is the only thing the failed run left behind."""
    assert error.evidence.is_dir() and list(folder.iterdir()) == [error.evidence]
    assert ".failed-" in error.evidence.name


def replace_worker(monkeypatch, code, prepare=None):
    from ves.cad import worker

    real = worker.Worker

    def fake(command, **options):
        if prepare:
            prepare(Path(options["cwd"]))
        return real([command[0], "-c", code], **options)

    monkeypatch.setattr(worker, "Worker", fake)


def exact_extent(shape):
    from ves.cad.kernel import exact_bounds

    minimum, maximum = exact_bounds(shape)
    return pytest.approx([*minimum, *maximum], abs=1e-6)


def test_bounds_of_trimmed_curved_parts_are_exact():
    """In every case but the last the kernel's own box is too large on one side."""
    from build123d import Cylinder, Pos, Rot, Sphere

    from ves.cad.kernel import _combine

    ball, turned = Sphere(5), Rot(90, 0, 0) * Sphere(5)
    cases = [
        (ball, Pos(0, 0, 7) * Rot(30, 0, 0) * ball, (-5, -5, -5, 5, 5, 3.5)),
        (turned, Pos(0, 0, 7) * turned, (-5, -5, -5, 5, 5, 3.5)),
        (Cylinder(5, 20), Pos(3, 4, 0) * ball, (-5, -5, -10, 5, 5, 10)),
        (turned, Pos(7, 0, 0) * turned, (-5, -5, -5, 3.5, 5, 5)),
    ]
    for target, tool, expected in cases:
        (result,) = _combine("cut", [target.solid()], [tool.solid()])
        assert exact_extent(result) == list(expected)


def test_bounds_of_tilted_curved_parts_are_exact():
    from build123d import Cylinder, Rot, Torus

    a, b = math.radians(20), math.radians(30)
    axis = (math.sin(b), -math.sin(a) * math.cos(b), math.cos(a) * math.cos(b))
    ring = [8 * math.sqrt(1 - c * c) + 3 for c in axis]
    rod = [10 * abs(c) + 5 * math.sqrt(1 - c * c) for c in axis]
    for shape, half in ((Torus(8, 3), ring), (Cylinder(5, 20), rod)):
        assert exact_extent((Rot(20, 30, 0) * shape).solid()) == [*(-h for h in half), *half]


def smooth_loft(*sections):
    """Sections as (profile, y, z, turn about x). A reviewer found both bodies below too small."""
    placed = [
        {
            "profile": profile,
            "placement": {
                "translation_mm": (0, y, z),
                "rotation_xyzw": (turn, 0, 0, math.sqrt(1 - turn * turn)),
            },
        }
        for profile, y, z, turn in sections
    ]
    return solids({"op": "loft", "id": "body", "ruled": False, "sections": placed})[0]


def arcs(*points):
    pairs = zip(points[1::2], [*points[2::2], points[0]], strict=True)
    segments = [{"kind": "arc", "through": a, "to": b} for a, b in pairs]
    return {"kind": "curve", "start": points[0], "segments": segments}


def ellipse(x, y):
    return {"kind": "ellipse", "x_radius": x, "y_radius": y}


def reviewed_lofts():
    turns = (-0.011009522, 0.005831593, -0.066953018, -0.054689568, -0.015889794)
    rings = (
        ((239, 0), (110, 128), (-100, 125), (-244, 0), (-101, -136), (115, -139)),
        ((283, 0), (145, 175), (-159, 156), (-246, 0), (-144, -167), (132, -146)),
        ((293, 0), (133, 188), (-162, 175), (-308, 0), (-169, -170), (138, -157)),
        ((280, 0), (158, 157), (-129, 178), (-317, 0), (-133, -150), (154, -162)),
        ((241, 0), (96, 150), (-119, 123), (-226, 0), (-123, -129), (101, -124)),
    )
    sides, heights = (-10, 24, -30, 22, -10), (0, 342, 685, 1027, 1370)
    sections = zip([arcs(*ring) for ring in rings], sides, heights, turns, strict=True)
    first = smooth_loft(*sections)
    second = smooth_loft(
        (ellipse(36, 30), 4, 0, -0.050358999),
        (ellipse(46, 33), 0, 27, 0.064877281),
        (ellipse(50, 30), 1, 55, 0.023037487),
        (ellipse(46, 34), 1, 82, 0.011176749),
        (ellipse(36, 21), -2, 109, -0.069042158),
    )
    return first, second


def test_bounds_of_smooth_lofts_are_not_too_small():
    """The kernel's distance search missed the farthest point by 5.6 mm and by 0.22 mm."""
    from build123d import Box, Pos

    from ves.cad.kernel import _combine, exact_bounds

    for body, old in zip(reviewed_lofts(), (235.97, 35.14), strict=True):
        top = exact_bounds(body)[1][1]
        assert top > old + 0.2
        # Cutting the part proves it: material just below the top, none just above.
        size = 2000
        for shift, found in ((-0.01, True), (0.001, False)):
            slab = (Pos(0, top + shift + size / 2, 0) * Box(size, size, 2 * size)).solid()
            assert bool(_combine("intersect", [body], [slab])) == found


def test_a_point_at_the_widest_place_of_a_smooth_part_is_inside():
    """Shape.bounding_box is 0.17 mm too small here, so the point check refused good parts."""
    import random

    from build123d import Box, Pos

    from ves.cad.fit_kernel import _distance
    from ves.cad.kernel import _outer_box, _Probe, exact_bounds

    for body in reviewed_lofts():
        low, high = exact_bounds(body)
        outer = _outer_box(body.faces())
        assert all(a <= b for a, b in zip(outer[0], low, strict=True))
        assert all(a >= b for a, b in zip(outer[1], high, strict=True))
    wall = (Pos(low[0] - 2, 0, 0) * Box(2, 500, 500)).solid()
    _, ((x, y, z), _) = _distance(body.wrapped, wall.wrapped)
    assert x == pytest.approx(low[0], abs=1e-3)
    point = (x + 0.05, y, z)
    assert body.bounding_box().min.X > point[0]
    probe, rng = _Probe([body]), random.Random(1)
    assert probe.holders(point, rng, 15) == 1
    assert probe.holders((x - 0.05, y, z), rng, 15) == 0


def tilted_rings(count, seed):
    """Tilted rings that the kernel's quick box does not hold, with the top of each."""
    import math
    import random

    from build123d import Location, Rot, Torus
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    rng, found = random.Random(seed), []
    while len(found) < count:
        turn = Rot(*[rng.uniform(0, 360) for _ in range(3)])
        wide = rng.uniform(8, 60)
        thin = rng.uniform(1, min(12, 0.9 * wide))
        ring, box = (turn * Torus(wide, thin)).solid(), Bnd_Box()
        BRepBndLib.Add_s(ring.wrapped, box, False)
        axis = (turn * Location((0, 0, 1))).position
        flat = math.sqrt(1 - axis.Z**2)
        # The highest point is that of the centre line plus the radius.
        high = wide * flat + thin
        if (missing := high - box.CornerMax().Z()) > 0.02:
            top = (-wide * axis.Z * axis.X / flat, -wide * axis.Z * axis.Y / flat, high)
            found.append((ring, wide, thin, top, missing))
    return found


def test_a_point_at_the_top_of_a_tilted_ring_is_inside():
    import random

    from ves.cad.kernel import _Probe

    for ring, _, _, (x, y, z), missing in tilted_rings(20, 3):
        probe, rng = _Probe([ring]), random.Random(1)
        assert probe.holders((x, y, z - missing / 2), rng, 15) == 1
        assert probe.holders((x, y, z + 0.01), rng, 15) == 0


def shared_with_ring(ring, low, size, depth) -> float:
    """The volume that a ring shares with an upright bar, from the formula of the ring."""
    import numpy as np
    from build123d import GeomType
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    (face,) = ring.faces().filter_by(GeomType.TORUS)
    torus = BRepAdaptor_Surface(face.wrapped).Torus()
    centre, axis = torus.Location(), torus.Axis().Direction()
    steps = (np.arange(80) + 0.5) / 80
    grid = np.stack(np.meshgrid(steps, steps, steps, indexing="ij"), axis=-1).reshape(-1, 3)
    points = np.array(low) + (grid - [0.5, 0.5, 0]) * [size, size, depth]
    away = points - [centre.X(), centre.Y(), centre.Z()]
    high = away @ [axis.X(), axis.Y(), axis.Z()]
    out = np.sqrt(np.maximum((away**2).sum(axis=1) - high**2, 0))
    inside = np.hypot(out - torus.MajorRadius(), high) < torus.MinorRadius()
    return float(inside.mean()) * size**2 * depth


def test_a_tool_that_grazes_the_top_of_a_tilted_ring_is_not_lost():
    """The kernel skips this shallow contact. Two overlapping bodies then passed as a union.

    The second try finds a few of the contacts. The others have to be refused.
    """
    from types import SimpleNamespace

    from build123d import Box, Pos

    from ves.cad.kernel import _boolean, _combine, _volume

    refused = found = 0
    for ring, wide, thin, (x, y, z), missing in tilted_rings(19, 1)[11:]:
        low = (x, y, z - 0.9 * missing)
        graze = (Pos(x, y, low[2] + 5) * Box(4, 4, 10)).solid()
        far = (Pos(-x, -y, 0) * Box(0.6 * thin, 0.6 * thin, 4 * (wide + thin))).solid()
        bodies = {"ring": [ring], "graze": [graze], "far": [far]}
        for op, tools in (("union", ["graze"]), ("cut", ["graze", "far"])):
            step = SimpleNamespace(op=op, id="step", target="ring", tools=tools)
            notes = {}
            try:
                result = _boolean(step, bodies, notes)
            except CadError as error:
                assert error.code == "boolean_mismatch"
                refused += 1
                continue
            found += 1
            assert [note["step"] for note in notes["retries"]] == ["step"]
            whole = _volume([ring])
            if op == "union":
                whole += _volume([graze])
            else:
                whole -= _volume(_combine("intersect", [ring], [far]))
            truth = shared_with_ring(ring, low, 4, missing)
            assert whole - _volume(result) == pytest.approx(truth, rel=0.2)
    assert refused >= 8 and found >= 3


def test_a_cut_that_leaves_the_top_of_a_tilted_ring_is_refused():
    """A complete recipe found in review. The tool's far part cuts, its near part was ignored."""

    def bar(name, size, distance, at):
        profile = {"kind": "rectangle", "width": size, "height": size}
        placement = {"translation_mm": at}
        return {
            "op": "extrude",
            "id": name,
            "profile": profile,
            "distance": distance,
            "placement": placement,
        }

    turn = [0.55584014261747, -0.08443283808113734, -0.8247024847631436, 0.061470670518971066]
    ring = {
        "op": "revolve",
        "id": "ring",
        "profile": {
            "kind": "circle",
            "radius": 12.185636752177274,
            "center": [54.55113085734875, 0],
        },
        "placement": {"rotation_xyzw": turn},
        "axis": {"direction": [0.0075277079128696495, -0.9781849050390248, 0.20759967525834905]},
    }
    x, y = 0.08714839056629523, 11.324461726876182
    with pytest.raises(CadError) as error:
        solids(
            ring,
            bar("near", 4, 10, [-x, y, 65.48318441808294]),
            bar("far", 6, 200, [x, -y, -100]),
            {"op": "union", "id": "both", "target": "far", "tools": ["near"]},
            {"op": "cut", "id": "body", "target": "ring", "tools": ["both"]},
        )
    assert error.value.code == "boolean_mismatch"


def test_right_cuts_that_were_refused_are_accepted():
    """A sample point lay at the widest place of a tilted ring; one ray made the kernel fail."""
    from types import SimpleNamespace

    from build123d import Box, Cylinder, Pos, Rot, Sphere, Torus

    from ves.cad.kernel import _boolean

    def cut(target, *tools):
        bodies = {"body": [target.solid()]}
        for i, (shape, at, turn) in enumerate(tools):
            bodies[f"tool-{i}"] = [(Pos(*at) * Rot(*turn) * shape).solid()]
        names = list(bodies)[1:]
        return _boolean(SimpleNamespace(op="cut", id="cut", target="body", tools=names), bodies)

    ring, bar, ball, rod = Torus(8, 2), Box(8, 6, 30), Sphere(6), Cylinder(3, 30)
    parts = cut(
        Torus(18, 6),
        (
            ring,
            (-3.8131012849953905, -12.273650317421133, 4.499595723427541),
            (245.37172199989635, 145.9509586446164, 261.78579696010496),
        ),
        (
            bar,
            (-5.617434728593967, -6.621190366501089, 3.4023103364798697),
            (0.6268974903011815, 270.2642548216741, 302.07988607416627),
        ),
        (
            ring,
            (15.835716943072967, -10.953319060289502, -4.882783822598565),
            (266.3668172384788, 91.1563978642219, 23.3918462801261),
        ),
        (
            bar,
            (17.95653020828209, 3.2103595938565164, -1.3929067607659484),
            (154.09899050024376, 99.05589094409267, 17.376514829915543),
        ),
    )
    assert sum(part.volume for part in parts) == pytest.approx(11397.19, abs=0.5)
    parts = cut(
        Cylinder(20, 12),
        (
            ball,
            (-17.55110832030218, -15.816203493708896, -2.3122723421075198),
            (241.92056831588494, 249.18666212536127, 243.2547564525988),
        ),
        (
            ball,
            (7.519353170657787, -7.720432484687398, -0.341023917023902),
            (276.18111344174315, 357.58814663975426, 197.6675423363597),
        ),
        (
            ring,
            (17.21252652325297, 15.705156274333788, -4.824955441833372),
            (165.22949626689498, 295.16316937195256, 348.51897059425187),
        ),
        (
            ball,
            (17.782810611066672, -4.07345950935677, 4.165547784089092),
            (334.99298003208014, 26.8606323698912, 32.509113930364244),
        ),
        (
            rod,
            (16.298652119516795, -13.226217376283062, 3.2021701061478396),
            (183.1479673135611, 319.2703774613434, 253.20133396586678),
        ),
    )
    assert parts and all(part.is_valid for part in parts)


@pytest.mark.parametrize("shape", ["corner", "ridge"])
@pytest.mark.parametrize("holes", [0, 6])
def test_a_corner_or_ridge_that_the_kernel_lost_is_found(shape, holes, monkeypatch):
    """The lost tool is simulated: the result of the union is the two bodies left as they were."""
    import math

    from build123d import Box, Cylinder, Pos, Rot

    from ves.cad import kernel

    size = 300
    block = Box(size, size, size)
    for i in range(holes):
        for j in range(holes):
            block -= Pos(-125 + 50 * i, -125 + 50 * j, -size / 2) * Cylinder(8, 40)
    if shape == "corner":
        tool = Rot(45, math.degrees(math.atan(1 / math.sqrt(2))), 0) * Box(size, size, size)
    else:
        tool = Rot(0, 45, 0) * Box(40, 200, 40)
    low = tool.bounding_box().min.Z
    for depth in (0.1, 0.75, 3):
        bodies = [block.solid()], [(Pos(39, 21, size / 2 - low - depth) * tool).solid()]
        for seed in range(5):
            monkeypatch.setattr(kernel, "CHECK_SEED", seed)
            with pytest.raises(CadError) as error:
                kernel._check_boolean("union", *bodies, [*bodies[0], *bodies[1]])
            assert error.value.code == "boolean_mismatch"


@pytest.mark.parametrize(
    ("outline", "expected"),
    [
        ([[-300, -300], [300, -300], [300, 300]], 500_000),
        ([[50, 50], [-300, -300], [-300, 300], [50, 300]], 500_000),
    ],
)
def test_a_cut_from_corner_to_corner_is_accepted(outline, expected):
    """The tool's face runs through two edges, halfway between the faces beside them."""
    cube = {
        "op": "extrude",
        "id": "cube",
        "profile": {"kind": "rectangle", "width": 100, "height": 100},
        "distance": 100,
    }
    tool = {
        "op": "extrude",
        "id": "tool",
        "profile": {"kind": "polygon", "points": outline},
        "distance": 300,
        "placement": {"translation_mm": [0, 0, -100]},
    }
    cut = {"op": "cut", "id": "body", "target": "cube", "tools": ["tool"]}
    assert volume(cube, tool, cut) == pytest.approx(expected, rel=1e-9)


@pytest.mark.parametrize("name", ["shaft", "tube", "cone", "ball", "ring"])
def test_a_cut_through_the_seam_of_a_round_part_is_accepted(name, monkeypatch):
    """The kernel starts a round face at a seam, which counts as an edge."""
    from types import SimpleNamespace

    from build123d import Box, Cone, Cylinder, Pos, Rot, Sphere, Torus

    from ves.cad import kernel

    part = {
        "shaft": Cylinder(20, 90),
        "tube": Cylinder(30, 60) - Cylinder(20, 60),
        "cone": Cone(30, 10, 50),
        "ball": Sphere(30),
        "ring": Torus(40, 9),
    }[name]
    step = SimpleNamespace(op="cut", id="cut", target="part", tools=["half"])
    for turn in (Rot(0, 0, 0), Rot(20, 31, 47)):
        half = (turn * Pos(0, 200, 0) * Box(400, 400, 400)).solid()
        bodies = {"part": [(turn * part).solid()], "half": [half]}
        for seed in range(4):
            monkeypatch.setattr(kernel, "CHECK_SEED", seed)
            left = kernel._boolean(step, bodies)
            assert sum(s.volume for s in left) == pytest.approx(part.volume / 2, rel=1e-6)


def turned_shapes(rng):
    """One of each kind of face, whole and trimmed, turned at random."""
    import math

    from build123d import (
        Axis,
        Box,
        Circle,
        Cone,
        Cylinder,
        Ellipse,
        Face,
        Plane,
        Pos,
        Rot,
        Sphere,
        Spline,
        Torus,
        Wire,
        extrude,
        fillet,
        loft,
        revolve,
        sweep,
    )

    u = rng.uniform

    def turn():
        return Rot(*[u(0, 360) for _ in range(3)])

    angles = [i * math.tau / 7 for i in range(7)]
    oval = [(25 + u(3, 6) * math.cos(a), 0, u(3, 6) * math.sin(a)) for a in angles]
    bend = Spline((0, 0, 0), (u(5, 10), 20, 3), (u(-9, 9), 40, 6), tangents=((0, 1, 0), (0, 1, 0)))
    hole = Pos(u(-6, 6), u(-6, 6), u(-9, 9)) * turn() * Cylinder(4, 80)
    shapes = {
        "ball": Sphere(u(3, 30)),
        "tube": Cylinder(u(2, 9), u(5, 50)),
        "cone": Cone(u(5, 20), u(1, 4), u(5, 40)),
        "cut cone": Cone(12, 3, 30) - hole,
        "ring": Torus(u(8, 60), u(1, 7)),
        "part of a ring": revolve(Pos(30, 0, 0) * Plane.XZ * Circle(u(3, 12)), Axis.Z, u(40, 320)),
        "cut ring": Torus(u(12, 40), u(1, 7))
        - Pos(u(-9, 9), u(-9, 9), 0) * turn() * Box(30, 30, 30),
        "spline ring": revolve(Face(Wire([Spline(*oval, periodic=True)])), Axis.Z, 360),
        "oval bar": extrude(Ellipse(u(8, 20), u(3, 7)), u(5, 30)),
        "sweep": sweep(Plane.XZ * Circle(u(1, 3)), path=bend),
        "loft": loft([Pos(u(-5, 5), 0, 20 * i) * Ellipse(u(10, 20), u(5, 9)) for i in range(4)]),
        "rounded box": fillet(Box(20, 16, 12).edges(), u(1, 4)),
    }
    return {name: turn() * shape for name, shape in shapes.items()}


def test_the_box_of_a_face_holds_every_point_of_it():
    import random

    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    from OCP.IntTools import IntTools_FClass2d
    from OCP.TopAbs import TopAbs_OUT

    from ves.cad.kernel import ENDLESS, _outer_box

    rng, endless = random.Random(5), set()
    for _ in range(8):
        for name, shape in turned_shapes(rng).items():
            for face in shape.faces():
                low, high = _outer_box([face])
                if (low, high) == ENDLESS:
                    endless.add(name)
                    continue
                surface = BRepAdaptor_Surface(face.wrapped)
                trim = IntTools_FClass2d(face.wrapped, 1e-7)
                u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
                for i in range(21 * 21):
                    u, v = u0 + (u1 - u0) * (i // 21) / 20, v0 + (v1 - v0) * (i % 21) / 20
                    if trim.Perform(gp_Pnt2d(u, v)) == TopAbs_OUT:
                        continue
                    at = surface.Value(u, v)
                    point = (at.X(), at.Y(), at.Z())
                    held = all(a <= p <= b for a, p, b in zip(low, point, high, strict=True))
                    assert held, (name, point, low, high)
    assert endless == {"spline ring"}  # no bound is proven there, so nothing is skipped


def test_the_point_check_tries_another_ray_when_the_kernel_fails():
    import random

    from OCP.Standard import Standard_NullObject

    from ves.cad.kernel import _Probe

    class Rays:
        def __init__(self, failures):
            self.failures, self.lines = failures, []

        def Perform(self, line, *_):
            self.lines.append(line.Direction().X())
            if len(self.lines) <= self.failures:
                raise Standard_NullObject("")

        def NbPnt(self):
            return 1

        def WParameter(self, _):
            return 5.0

    rays = Rays(2)
    assert _Probe._odd(rays, (0, 0, 0), random.Random(1))
    assert len(set(rays.lines)) == 3
    with pytest.raises(Standard_NullObject):
        _Probe._odd(Rays(99), (0, 0, 0), random.Random(1))


def test_bounds_find_the_top_of_an_edge_wherever_it_is_sampled():
    """The same slanted cut through a cylinder, turned so that its top moves along the edge."""
    from build123d import Box, Cylinder, Pos, Rot

    from ves.cad.kernel import _combine, exact_bounds

    for turn in range(0, 180, 9):
        keep = (Rot(20, 0, 0) * Pos(0, 0, -20) * Box(60, 60, 40)).solid()
        rod = (Rot(0, 0, turn) * Cylinder(5, 24)).solid()
        low, high = exact_bounds(_combine("intersect", [rod], [keep])[0])
        assert high[2] == pytest.approx(5 * math.tan(math.radians(20)), abs=1e-6)
        assert [*low, *high[:2]] == pytest.approx([-5, -5, -12, 5, 5], abs=1e-6)


def test_bounds_do_not_change_the_part():
    """A mesh stored on the part would end up in part.brep."""
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location

    from ves.cad.kernel import exact_bounds

    body = solids(box())[0]
    ball = smooth_loft(
        (ellipse(9, 5), 0, 0, 0), (ellipse(7, 6), 0, 9, 0), (ellipse(5, 5), 1, 20, 0)
    )
    for shape in (body, ball):
        exact_bounds(shape)
        assert all(
            BRep_Tool.Triangulation_s(f.wrapped, TopLoc_Location()) is None for f in shape.faces()
        )


def test_bounds_are_refused_when_a_climb_does_not_settle():
    from OCP.gp import gp_Pnt

    from ves.cad.kernel import _climb_face

    class Endless:
        """A plane that rises for ever, so no highest point exists."""

        def Value(self, u, v):
            return gp_Pnt(u, v, u)

        def D2(self, u, v, point, du, dv, duu, dvv, duv):
            du.SetCoord(1, 0, 1)
            dv.SetCoord(0, 1, 0)

    with pytest.raises(CadError, match="could not be measured"):
        _climb_face(Endless(), lambda u, v: True, 3, 1, (0.0, 0.0))


def long_ruled_body():
    """An invented 5.3 m ruled body with three round holes, about the size of a vehicle."""
    turn = {"rotation_xyzw": (0.5, 0.5, 0.5, 0.5)}
    sections = []
    for i in range(5):
        u = i / 4
        size = 0.55 + 0.45 * math.sin(PI * (0.1 + 0.8 * u))
        angles = [2 * PI * k / 8 + 0.1 * u for k in range(8)]
        points = [(700 * size * math.cos(t), 500 * size * math.sin(t)) for t in angles]
        placement = {"translation_mm": (5300 * u, 0, 600), **turn}
        sections.append({"profile": {"kind": "polygon", "points": points}, "placement": placement})
    steps, last = [{"op": "loft", "id": "body", "ruled": True, "sections": sections}], "body"
    across = {"rotation_xyzw": (-math.sqrt(0.5), 0, 0, math.sqrt(0.5))}
    for i in range(3):
        placement = {"translation_mm": (700 + 900 * i, -1500, 400), **across}
        circle = {"kind": "circle", "radius": 150 + 7 * i}
        rod = {"op": "extrude", "id": f"rod{i}", "profile": circle, "distance": 3000}
        steps.append({**rod, "placement": placement})
        steps.append({"op": "cut", "id": f"hole{i}", "target": last, "tools": [f"rod{i}"]})
        last = f"hole{i}"
    return solids(*steps)[0]


def test_read_back_of_a_long_ruled_body(tmp_path):
    """Default integration was 1.8e-4 mm off on such a body, so a good file was refused."""
    from build123d import Box, Pos, export_step, import_step

    from ves.cad.kernel import _combine, compare, measure

    body = long_ruled_body()
    export_step(body, tmp_path / "body.step")
    source = measure(body)
    found = compare(source, measure(import_step(tmp_path / "body.step")))
    assert found["centroid_mm"] < 1e-6 and found["area_relative"] < 1e-10
    for size in (5, 20):
        hollow = _combine("cut", [body], [(Pos(3000, 0, 600) * Box(size, size, size)).solid()])[0]
        changed = {**measure(hollow), "faces": source["faces"]}
        with pytest.raises(CadError, match="roundtrip_mismatch"):
            compare(source, changed)


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"volume_mm3": 1000 * (1 + 2e-6)}, "volume_relative"),
        ({"area_mm2": 600 * (1 - 2e-6)}, "area_relative"),
        ({"centroid_mm": [0, 2e-4, 0]}, "centroid_mm"),
        ({"bounds": {"minimum_mm": (-5, -5, -5), "maximum_mm": (5, 5, 5.0002)}}, "bounds_mm"),
        ({"volume_mm3": math.nan}, "volume_relative"),
        ({"solids": 2}, "solids changed from 1 to 2"),
        ({"faces": 7}, "faces changed from 6 to 7"),
        ({"valid": False}, "invalid solid"),
    ],
)
def test_read_back_comparison_rejects_each_kind_of_change(change, text):
    from ves.cad.kernel import compare

    source = {
        "valid": True,
        "solids": 1,
        "faces": 6,
        "volume_mm3": 1000.0,
        "area_mm2": 600.0,
        "centroid_mm": [0, 0, 0],
        "bounds": {"minimum_mm": (-5, -5, -5), "maximum_mm": (5, 5, 5)},
    }
    assert set(compare(source, source)) == set(TOLERANCES)
    with pytest.raises(CadError, match=text) as caught:
        compare(source, {**source, **change})
    assert caught.value.code == "roundtrip_mismatch"


def test_build_compares_the_file_it_wrote(tmp_path, monkeypatch):
    from ves.cad import kernel

    def shrunk(shape, path, **options):
        return write(shape.scale(0.999), path, **options)

    write = kernel.export_step
    monkeypatch.setattr(kernel, "export_step", shrunk)
    with pytest.raises(CadError, match="roundtrip_mismatch"):
        kernel.build(load_recipe(recipe(box())), tmp_path)


def with_a_border_beside_its_edge(solid, off):
    """As cuts and unions of a large body leave it: on one face an edge is drawn off its place."""
    from build123d import Axis
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.gp import gp_Vec2d

    face = solid.faces().sort_by(Axis.Z)[-1]
    edge = face.edges().sort_by(Axis.X)[-1].wrapped
    curve = BRep_Tool.CurveOnSurface_s(edge, face.wrapped, 0.0, 0.0)
    way = gp_Vec2d(curve.Value(0), curve.Value(1)).GetNormal() * off
    BRep_Builder().UpdateEdge(edge, curve.Translated(way), face.wrapped, 1.1 * off)
    return solid


def test_a_border_drawn_beside_its_edge_is_drawn_anew(tmp_path, monkeypatch):
    """Such a body is right, but was refused: its centre was 1.8e-4 mm off that of the file."""
    from ves.cad import kernel

    good = kernel.measure(solids(box())[0])
    spoiled = with_a_border_beside_its_edge(solids(box())[0], 0.004)
    monkeypatch.setattr(kernel, "evaluate", lambda recipe, notes: [spoiled])
    (tmp_path / "part").mkdir()
    with monkeypatch.context() as as_before:
        as_before.setattr(kernel, "_with_exact_borders", lambda solids: None)
        with pytest.raises(CadError, match="deviates"):
            kernel.build(load_recipe(recipe(box())), tmp_path / "part")
    made = kernel.build(load_recipe(recipe(box())), tmp_path / "part")
    assert made["measured"]["volume_mm3"] == pytest.approx(good["volume_mm3"], rel=1e-9)
    for one in made["artifacts"]:
        kernel.compare(good, one["measured"])
    # A file with another shape is still refused.
    write = kernel.export_step
    monkeypatch.setattr(
        kernel, "export_step", lambda shape, *a, **k: write(shape.scale(1.00001), *a, **k)
    )
    with pytest.raises(CadError, match="deviates"):
        kernel.build(load_recipe(recipe(box())), tmp_path / "part")


def test_a_redrawn_part_that_is_another_one_is_refused(tmp_path, monkeypatch):
    from ves.cad import kernel

    spoiled = with_a_border_beside_its_edge(solids(box())[0], 0.004)
    others = [
        (solids(box(size=(10, 10, 10.01))), "volume_relative deviates by"),
        (solids(box(at=(0.01, 0, 0))), "centroid_mm deviates by 0.0095"),
    ]
    monkeypatch.setattr(kernel, "evaluate", lambda recipe, notes: [spoiled])
    for changed, text in others:
        monkeypatch.setattr(kernel, "_with_exact_borders", lambda _, changed=changed: changed)
        (tmp_path / text[:8]).mkdir()
        with pytest.raises(CadError, match=f"is another one than before: {text}"):
            kernel.build(load_recipe(recipe(box())), tmp_path / text[:8])


def test_exact_borders_leave_a_seam_and_good_edges_alone():
    from build123d import Cylinder
    from OCP.BRep import BRep_Builder

    from ves.cad import kernel

    # The seam of a cylinder has two curves on its face.
    body = (solids(box())[0] - Cylinder(3, 400)).solid()
    before = kernel.measure(body)
    seam = body.faces().filter_by(lambda face: face.geom_type.name == "CYLINDER")[0].edges()
    for edge in seam:
        BRep_Builder().UpdateEdge(edge.wrapped, 0.001)
    (again,) = kernel._with_exact_borders([with_a_border_beside_its_edge(body, 0.004)])
    assert kernel.compare(before, kernel.measure(again))["centroid_mm"] < 1e-7
    # A good solid beside a spoiled one stays as it is.
    clean = solids(box())[0]
    pair = kernel._with_exact_borders([with_a_border_beside_its_edge(body, 0.004), clean])
    assert kernel.compare(before, kernel.measure(pair[0])) and pair[1] is clean
    # Nothing to draw anew: the first answer counts.
    assert kernel._with_exact_borders(solids(box())) is None


@pytest.mark.skipif(not MEMORY_LIMITED, reason="No memory limit on this system")
def test_memory_limit_is_applied_and_enforced(tmp_path, monkeypatch, built):
    from ves.cad import worker

    assert built["box"].report.memory_limit_bytes == worker.MEMORY_LIMIT_BYTES == 4 * 1024**3
    monkeypatch.setattr(worker, "MEMORY_LIMIT_BYTES", 128 * 1024**2)
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "small")
    # The worker may lack the memory to report the reason itself, above all on Windows.
    assert caught.value.code in ("kernel_load_failed", "worker_crashed"), str(caught.value)
    only_evidence(tmp_path, caught.value)


@pytest.mark.skipif(sys.platform != "linux", reason="Uses a POSIX resource limit")
def test_report_gives_the_limit_that_is_in_force(tmp_path):
    script = (
        "import resource, sys; from pathlib import Path; from ves.cad.worker import run_recipe\n"
        "resource.setrlimit(resource.RLIMIT_AS, (3 * 1024**3, 3 * 1024**3))\n"
        "print(run_recipe(Path(sys.argv[1]), Path(sys.argv[2])).report.memory_limit_bytes)"
    )
    command = [sys.executable, "-c", script, str(FOLDER / "box.json"), str(tmp_path / "box")]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == str(3 * 1024**3), done.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="File size is limited on Linux only")
def test_file_size_limit_reports_an_export_failure(tmp_path, monkeypatch):
    low = "from ves.cad import worker; worker.FILE_LIMIT_BYTES = 8192; "
    replace_worker(monkeypatch, low + "raise SystemExit(worker.main())")
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "small")
    assert caught.value.code == "export_failed", str(caught.value)


def test_missing_artifact_is_a_cad_error_with_evidence(tmp_path, monkeypatch, built):
    source = built["box"].output

    def prepare(stage):
        for name in ("part.brep", "report.json"):
            (stage / name).write_bytes((source / name).read_bytes())

    replace_worker(monkeypatch, "pass", prepare)
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "missing")
    assert caught.value.code == "file_error"
    only_evidence(tmp_path, caught.value)


def test_report_with_another_purpose_is_refused(tmp_path, monkeypatch, built):
    source = built["box"].output

    def prepare(stage):
        for name in ("part.step", "part.brep"):
            (stage / name).write_bytes((source / name).read_bytes())
        report = json.loads((source / "report.json").read_text("utf-8"))
        report["purpose"] = "preliminary_test"
        (stage / "report.json").write_text(json.dumps(report), "utf-8")

    replace_worker(monkeypatch, "pass", prepare)
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "relabelled")
    assert caught.value.code == "invalid_report"
    only_evidence(tmp_path, caught.value)


def test_part_contract_mismatch_is_a_cad_error_with_evidence(tmp_path, monkeypatch, built):
    from ves.cad import worker

    def refuse(recipe, report):
        return PartDefinition.model_validate({})

    source = built["box"].output

    def prepare(stage):
        for name in ("part.step", "part.brep", "report.json"):
            (stage / name).write_bytes((source / name).read_bytes())

    replace_worker(monkeypatch, "pass", prepare)
    monkeypatch.setattr(worker, "part_definition", refuse)
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "unfit")
    assert caught.value.code == "invalid_report"
    only_evidence(tmp_path, caught.value)


def test_failing_cancel_function_is_a_cad_error_with_evidence(tmp_path):
    def broken():
        raise RuntimeError("caller fault")

    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "broken", cancelled=broken)
    assert caught.value.code == "cancel_check_failed"
    only_evidence(tmp_path, caught.value)


def test_unusable_output_path_is_a_cad_error(tmp_path):
    (tmp_path / "file").write_text("x", "utf-8")
    for output in (tmp_path / "file" / "out", tmp_path / ("n" * 300)):
        with pytest.raises(CadError) as caught:
            run_recipe(FOLDER / "box.json", output)
        assert caught.value.code == "file_error" and caught.value.evidence is None
    assert [p.name for p in tmp_path.iterdir()] == ["file"]


def test_long_text_survives_whole_and_input_limit_ignores_the_rewrite(tmp_path):
    text = "\u00e9" * 1890 + " LICENCE-X"
    parameters = {f"p{i}": "\u00e9" * 500 for i in range(256)}
    data = recipe(box(), provenance=text, parameters=parameters)
    path = tmp_path / "recipe.json"
    sockets = json.loads(fixture_text("box"))["sockets"]
    data["sockets"] = [
        {
            **sockets[0],
            "socket_id": f"00000000-0000-4000-8000-{i:012d}",
            "name": f"s{i}",
            "mates_with": [f"{'m' * 90}{j}" for j in range(16)],
        }
        for i in range(256)
    ]
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    assert path.stat().st_size < 1024 * 1024
    result = run_recipe(path, tmp_path / "out")
    assert text in result.part.provenance and result.part.parameters == parameters


def test_briefly_locked_folder_is_renamed_after_a_retry(tmp_path, monkeypatch):
    from ves.cad import worker

    calls = []

    def locked_twice(self, target):
        calls.append(target)
        if len(calls) < 3:
            raise PermissionError(13, "in use")
        return rename(self, target)

    rename = Path.rename
    monkeypatch.setattr(Path, "rename", locked_twice)
    (tmp_path / "a").mkdir()
    worker._rename(tmp_path / "a", tmp_path / "b")
    assert len(calls) == 3 and [p.name for p in tmp_path.iterdir()] == ["b"]
    monkeypatch.setattr(worker, "RENAME_WAIT_S", 0)
    calls.clear()
    with pytest.raises(PermissionError):
        worker._rename(tmp_path / "b", tmp_path / "c")


def oval(half_x=100, half_y=60, count=48) -> dict:
    turns = [2 * PI * i / count for i in range(count)]
    points = [(half_x * math.cos(t), half_y * math.sin(t)) for t in turns]
    return {"kind": "closed_spline", "points": points}


def area_inside(profile) -> float:
    """Follow the outline in 100,000 straight pieces, without the kernel's integration."""
    import numpy as np

    from ves.cad import kernel

    step = {"op": "extrude", "id": "plate", "profile": profile, "distance": 10}
    wire = kernel._profile_wire(load_recipe(recipe(step)).steps[0].profile)
    total = 0.0
    for edge in wire.edges():
        curve = kernel.BRepAdaptor_Curve(edge.wrapped)
        spots = np.linspace(curve.FirstParameter(), curve.LastParameter(), 100_001)
        x, y = np.array([kernel._xyz(curve.Value(float(u)))[:2] for u in spots]).T
        way = -1 if edge.is_forward is False else 1
        total += way * float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1])) / 2
    return abs(total)


def wavy() -> dict:
    line = [(x, 40 + 20 * math.sin(x / 9)) for x in range(0, 201, 5)]
    return {
        "kind": "curve",
        "start": line[0],
        "segments": [
            {"kind": "spline", "through": line[1:-1], "to": line[-1]},
            {"kind": "line", "to": (200, 0)},
            {"kind": "line", "to": (0, 0)},
            {"kind": "line", "to": line[0]},
        ],
    }


@pytest.mark.parametrize("profile", [oval(count=12), oval(), wavy()], ids=["12", "48", "wavy"])
def test_volume_and_area_are_right_for_an_outline_with_many_points(profile):
    from ves.cad import kernel

    step = {"op": "extrude", "id": "plate", "profile": profile, "distance": 10}
    result = solids(step)
    inside, found = area_inside(profile), kernel.measure(kernel.Compound(result))
    assert found["volume_mm3"] == pytest.approx(10 * inside, rel=1e-6)
    around = sum(edge.length for edge in result[0].edges()) - 40 * (profile["kind"] == "curve")
    if profile["kind"] == "closed_spline":
        around -= 10  # the seam of the side
    assert found["area_mm2"] == pytest.approx(2 * inside + around / 2 * 10, rel=1e-6)


def test_a_closed_spline_has_no_joint_and_can_be_pressed_in():
    from ves.cad import kernel

    plate = {"op": "extrude", "id": "plate", "profile": oval(), "distance": 10}
    edge = solids(plate)[0].faces().sort_by()[-1].outer_wire().edges()
    assert len(edge) == 1
    assert (edge[0] % 0).get_angle(edge[0] % 1) < 0.01
    press = recess(profile=oval(12, 8), depth=2, rim_radius=0.5, foot_radius=0.5)
    notes = {}
    kernel.evaluate(load_recipe(recipe(box(size=(40, 30, 10)), press)), notes)
    assert notes["recesses"][0]["depth_mm"] == 2


def test_outlines_that_cross_themselves_are_refused():
    loop = {
        "kind": "curve",
        "start": (0, 0),
        "segments": [
            {
                "kind": "spline",
                "through": [(20, 10), (30, 30), (15, 40), (5, 30), (20, 8)],
                "to": (60, 0),
            },
            {"kind": "line", "to": (60, -30)},
            {"kind": "line", "to": (0, -30)},
            {"kind": "line", "to": (0, 0)},
        ],
    }
    crossed = {"kind": "closed_spline", "points": [(0, 0), (20, 10), (20, 0), (0, 10)]}
    for profile in (loop, crossed):
        step = {"op": "extrude", "id": "plate", "profile": profile, "distance": 10}
        assert "crosses itself" in fails("invalid_profile", step)
    repeated = {"kind": "closed_spline", "points": [*oval()["points"], oval()["points"][0]]}
    with pytest.raises(CadError):
        load_recipe(recipe({"op": "extrude", "id": "p", "profile": repeated, "distance": 1}))


def test_volume_is_right_for_an_outline_with_strong_waves():
    turns = [2 * PI * i / 60 for i in range(60)]
    points = [
        ((90 + 25 * math.sin(9 * t)) * math.cos(t), (90 + 25 * math.sin(9 * t)) * math.sin(t))
        for t in turns
    ]
    profile = {"kind": "closed_spline", "points": points}
    from ves.cad import kernel

    result = solids({"op": "extrude", "id": "star", "profile": profile, "distance": 10})
    assert kernel._volume(result) == pytest.approx(10 * area_inside(profile), rel=1e-6)


def test_a_measurement_that_loses_a_piece_of_a_face_is_refused(monkeypatch):
    from ves.cad import kernel

    whole = solids(box(size=(40, 30, 10)))[0]
    small = solids(box(size=(4, 3, 1)))[0].faces()[0].wrapped
    real, calls = kernel._cut_at_knots, []

    def lossy(face):
        calls.append(face)
        return small if len(calls) == 1 else real(face)

    monkeypatch.setattr(kernel, "_KNOWN_PROPERTIES", [])
    monkeypatch.setattr(kernel, "_cut_at_knots", lossy)
    with pytest.raises(CadError, match="uncertain"):
        kernel._properties(whole)


def test_bead_with_a_right_angle_and_long_legs():
    line = {
        "start": (-150, -120),
        "segments": [
            {"kind": "line", "to": (120, -120)},
            {"kind": "arc", "through": (141.213, -111.213), "to": (150, -90)},
            {"kind": "line", "to": (150, 160)},
        ],
    }
    top = {"at": (0, 0, 30), "turn": (1, 0, 0, 0)}
    from ves.cad import kernel

    notes = {}
    step = {**bead(**top), "line": line}
    kernel.evaluate(load_recipe(recipe(box("skin", (400, 400, 30)), step)), notes)
    assert notes["beads"][0]["steepest_slant_rad"] == pytest.approx(0, abs=1e-6)


SLIM = {
    "brake line": {
        "op": "sweep",
        "profile": {"kind": "circle", "radius": 1.5},
        "path": {
            "kind": "spline",
            "points": [(0, 0, 0), (900, 60, 0), (2000, -40, 80), (3000, 50, 20), (4000, 0, 0)],
        },
        "x_axis": (0, 1, 0),
    },
    "round rod": {"op": "extrude", "profile": oval(2, 2, 12), "distance": 4000},
    "flat ellipse": {
        "op": "extrude",
        "profile": {"kind": "ellipse", "x_radius": 600, "y_radius": 5},
        "distance": 10,
    },
    "wire": {"op": "extrude", "profile": {"kind": "circle", "radius": 0.5}, "distance": 4000},
}


@pytest.mark.parametrize("name", SLIM)
def test_slim_parts_can_be_measured(name):
    from ves.cad import kernel

    found = kernel.measure(kernel.Compound(solids({"id": "slim", **SLIM[name]})))
    if name == "wire":
        assert found["volume_mm3"] == pytest.approx(PI * 0.25 * 4000, rel=1e-9)
        assert found["area_mm2"] == pytest.approx(PI * 4000 + PI / 2, rel=1e-9)
    if name == "flat ellipse":
        assert found["volume_mm3"] == pytest.approx(PI * 600 * 5 * 10, rel=1e-9)
    if name == "round rod":
        assert found["volume_mm3"] == pytest.approx(4000 * area_inside(oval(2, 2, 12)), rel=1e-6)
    assert found["valid"]


def recess_across_a_sharp_line(lean, height, **changes):
    """A field in a side whose upper and lower half are two lofts that meet at 750 mm."""

    def skin(name, lean):
        sections = []
        for x, width in zip((-1500, -750, 0, 750, 1500), (850, 890, 905, 895, 860), strict=True):
            side = [
                (width + lean * (z - 750) - ((z - 750) / 900) ** 2 * 40, z)
                for z in (100, 400, 700, 1000, 1300)
            ]
            other = [(-y, z) for y, z in reversed(side)]
            segments = [
                {"kind": "spline", "through": side[1:-1], "to": side[-1]},
                {"kind": "line", "to": other[0]},
                {"kind": "spline", "through": other[1:-1], "to": other[-1]},
                {"kind": "line", "to": side[0]},
            ]
            profile = {"kind": "curve", "start": side[0], "segments": segments}
            place = {"translation_mm": (x, 0, 0), "rotation_xyzw": (0.5, 0.5, 0.5, 0.5)}
            sections.append({"profile": profile, "placement": place})
        return {"op": "loft", "id": name, "sections": sections}

    points = []
    for index in range(48):
        turn = 2 * math.pi * index / 48 + math.pi / 4
        points.append(
            tuple(
                round(size * math.copysign(abs(share) ** 0.5, share), 6)
                for size, share in ((450, math.cos(turn)), (300, math.sin(turn)))
            )
        )
    segments = []
    for first in (0, 12, 24, 36):
        part = [points[i % 48] for i in range(first + 1, first + 13)]
        segments.append({"kind": "spline", "through": part[:-1], "to": part[-1]})
    field = {
        "op": "recess",
        "id": "field",
        "target": "body",
        "depth": 12,
        "rim_radius": 5,
        "profile": {"kind": "curve", "start": points[0], "segments": segments},
        "placement": {
            "translation_mm": (0, 905, height),
            "rotation_xyzw": (math.sqrt(0.5), 0, 0, math.sqrt(0.5)),
        },
        **changes,
    }
    cross = {"op": "intersect", "id": "body", "target": "low", "tools": ["up"]}
    return solids(skin("low", lean), skin("up", -lean), cross, field)


def test_recess_across_the_sharp_line_between_two_lofts():
    """The kernel misses both faces beside that line for four of ten rays from one sample point."""
    assert len(recess_across_a_sharp_line(0.175, 850)) == 1


@pytest.mark.parametrize("lean", [0.1, 0.175])
def test_foot_is_rounded_before_the_rim_where_only_that_works(lean):
    (part,) = recess_across_a_sharp_line(lean, 750, depth=25, foot_radius=5)
    assert part.is_valid


def test_recess_too_shallow_for_its_rounds_says_how_deep_it_must_be():
    """Beside a skin that slants by 10 degrees, 5 mm of radius take 6 mm of the wall."""
    with pytest.raises(CadError, match=r"nothing of a wall.*depth of more than 1[0-9]\.\d mm"):
        recess_across_a_sharp_line(0.35, 810, depth=12, foot_radius=5)


def test_round_that_does_not_fit_across_a_sharp_line_names_the_way_out():
    with pytest.raises(CadError, match="first round that line with a fillet of at least 10 mm"):
        recess_across_a_sharp_line(0.175, 970, depth=25, foot_radius=5)


@pytest.mark.parametrize("op", ["fillet", "chamfer"])
def test_edge_that_bends_too_little_is_refused_and_not_skipped(op):
    """The kernel rounded the other edge and left this one sharp, without an error."""
    rise = 50 * math.tan(math.radians(2.5))
    roof = [(0, 0), (100, 0), (100, 40), (50, 40 + rise), (0, 40)]
    block = {
        "op": "extrude",
        "id": "roof",
        "profile": {"kind": "polygon", "points": roof},
        "distance": 30,
    }
    edges = {"minimum_mm": (40, 39, -1), "maximum_mm": (101, 50, 31), "expected_count": 4}
    with pytest.raises(
        CadError, match=r"\(50\.00, 42\.18, 15\.00\) mm, 30\.0 mm.*only 5\.0 "
    ) as no:
        solids(block, {"op": op, "id": "r", "target": "roof", "edges": edges, "size": 2})
    assert no.value.code == "edge_selection"


@pytest.mark.parametrize("op", ["fillet", "chamfer"])
def test_smooth_edges_among_the_chosen_ones_are_left_alone(op):
    """The seam of a cylinder, and the lines where an earlier round meets the flat sides."""
    from ves.cad.kernel import _bend_along

    def rest(count):
        everywhere = {"minimum_mm": (-99, -99, -99), "maximum_mm": (99, 99, 99)}
        edges = {**everywhere, "expected_count": count}
        return {"op": op, "id": "rest", "target": "part", "edges": edges, "size": 2}

    rod = {"kind": "circle", "radius": 20}
    (part,) = solids({"op": "extrude", "id": "part", "profile": rod, "distance": 30}, rest(3))
    assert part.is_valid and len(part.faces()) == 5
    corner = {"minimum_mm": (29, 19, -99), "maximum_mm": (31, 21, 99), "expected_count": 1}
    first = {"op": "fillet", "id": "part", "target": "box", "edges": corner, "size": 5}
    (part,) = solids(box("box", (60, 40, 20)), first, rest(15))
    assert part.is_valid
    assert not [
        edge
        for edge in part.edges()
        if edge.length > 5 and op == "fillet" and _bend_along(part, edge) > 0.5
    ]


def test_a_seam_with_a_kink_is_not_taken_for_smooth():
    """Both sides of a seam are the same face, so each has to be read on its own."""
    from types import SimpleNamespace

    from build123d import Face, Solid, Spline, Wire

    from ves.cad.kernel import _bend_along, _bending

    drop = Spline((0, 0), (30, 20), (60, 0), (30, -20), (0, 0), tangents=((1, 1), (-1, 1)))
    body = Solid.extrude(Face(Wire([drop])), (0, 0, 10))
    (seam,) = [edge for edge in body.edges() if abs(edge.position_at(0.5).Z - 5) < 1e-6]
    assert _bend_along(body, seam) == pytest.approx(90, abs=0.1)
    nothing = SimpleNamespace(Contour=lambda _: 0)
    with pytest.raises(ValueError, match=r"cannot round or chamfer the edge at \(0\.00, 0\.00, 5"):
        _bending(body, nothing, [seam])


def test_refusals_of_a_recess_do_not_blame_the_depth_or_a_slight_edge():
    slope = 150 * math.tan(math.radians(10))

    def field(profile, rise, **changes):
        wedge = [(-150, -100), (150, -100), (150, 100 + rise), (-150, 100 - rise)]
        side = {"kind": "polygon", "points": wedge}
        return (
            {"op": "extrude", "id": "side", "profile": side, "distance": 300},
            {
                "op": "recess",
                "id": "field",
                "target": "side",
                "profile": profile,
                "rim_radius": 5,
                "foot_radius": 5,
                "placement": {
                    "translation_mm": (0, 400, 150),
                    "rotation_xyzw": (math.sqrt(0.5), 0, 0, math.sqrt(0.5)),
                },
                **changes,
            },
        )

    sharp = {"kind": "rectangle", "width": 80, "height": 60}
    assert "depth of more than 11.9 mm" in fails("invalid_recess", *field(sharp, slope, depth=11))
    text = fails("invalid_recess", *field(sharp, slope, depth=20))
    assert "The depth is enough" in text and "a radius of more than 5 mm" in text
    steep = field({"kind": "circle", "radius": 35}, 150 * math.tan(math.radians(50)), depth=10)
    assert "does not fit the recess" in fails("invalid_recess", *steep)


def test_piece_of_a_face_lost_while_measuring_is_noticed_and_the_face_cut_again(monkeypatch):
    """Seen on a car body: 5% of one small face was lost, and 0.1% of the volume with it."""
    from build123d import Compound, Cylinder, Pos

    from ves.cad import kernel

    solid = (Cylinder(40, 30) - Pos(12, 5, 0) * Cylinder(6, 40)).solids()[0]
    faces, divide, asked = solid.faces(), kernel._divide, []

    def forgetful(good_from):
        def cut(shape, count):
            asked.append(shape)
            pieces = kernel.Shape.cast(divide(shape, count)).faces()
            return Compound(pieces if len(asked) > good_from else pieces[1:]).wrapped

        return cut

    wanted = math.pi * (40**2 - 6**2) * 30
    assert kernel._solid_volume(solid) == pytest.approx(wanted, rel=1e-9)
    kernel._KNOWN_PROPERTIES.clear()
    for good_from in range(kernel.CUT_STARTS + kernel.CUT_MORE_PARTS):
        for face in faces:
            asked.clear()
            monkeypatch.setattr(kernel, "_divide", forgetful(good_from))
            pieces = kernel.Shape.cast(kernel._cut_at_knots(face)).faces()
            assert sum(p.area for p in pieces) == pytest.approx(face.area, rel=1e-6)
            assert len(asked) == good_from + 1
    monkeypatch.setattr(kernel, "_divide", forgetful(math.inf))
    with pytest.raises(CadError, match="changed") as refused:
        kernel._solid_volume(solid)
    assert refused.value.code == "kernel_error"


def test_face_with_a_loose_border_is_cut_in_the_best_way(monkeypatch):
    """An edge up to 0.6 mm off its face, made by the kernel, changes every cut of that face."""
    from build123d import Box

    from ves.cad import kernel

    face, cuts = Box(100, 80, 5).faces()[0], []
    whole = kernel._parameter_area(face.wrapped)

    def one_piece(shape, count):
        cuts.append(kernel._started_at(face, 1))
        return cuts[-1]

    def loose(misses):
        cuts.clear()
        found = iter([0.0, *misses])
        monkeypatch.setattr(kernel, "_parameter_area", lambda _: whole * (1 + next(found)))

    monkeypatch.setattr(kernel, "_divide", one_piece)
    loose([8e-5, 8e-5, -7e-5, 8e-5, 2e-5, 9e-5])
    assert kernel._cut_at_knots(face) is cuts[4]
    loose([2e-4] * 6)
    with pytest.raises(CadError, match="changed 0.0002 of a face"):
        kernel._cut_at_knots(face)


@pytest.mark.parametrize("op", ["union", "cut", "intersect"])
def test_wrong_boolean_is_tried_again_and_the_report_says_so(op, monkeypatch):
    """On a wavy skin the kernel missed two of six wheel cuts, and a tolerance of 0.01 mm helped."""
    from ves.cad import kernel

    combine, used = kernel._combine, []

    def misses(helps):
        def fake(kind, target, tools, fuzzy=0):
            used.append(fuzzy)
            return combine(kind, target, tools, fuzzy) if fuzzy and helps else list(target)

        return fake

    one, other = (
        {
            "op": "extrude",
            "id": name,
            "profile": {"kind": "circle", "radius": 20},
            "placement": {"translation_mm": (x, 0, 0)},
            "distance": 30,
        }
        for name, x in (("one", 0), ("other", 25))
    )
    steps = [one, other, {"op": op, "id": "both", "target": "one", "tools": ["other"]}]
    right = kernel._volume(solids(*steps))
    monkeypatch.setattr(kernel, "_combine", misses(True))
    notes = {}
    found = kernel.evaluate(load_recipe(recipe(*steps)), notes)
    assert kernel._volume(found) == pytest.approx(right, rel=1e-6)
    assert notes["retries"] == [{"step": "both", "tolerance_mm": 0.01}]
    assert used[:2] == [0, 0.01]
    monkeypatch.setattr(kernel, "_combine", misses(False))
    with pytest.raises(CadError) as refused:
        solids(*steps)
    assert refused.value.code == "boolean_mismatch"


@pytest.mark.parametrize("op", ["union", "cut", "intersect"])
def test_boolean_whose_faces_seem_to_cross_is_tried_again(op, monkeypatch):
    """The faces of a wheel arch on a very large skin only met, but the checker let them cross."""
    from ves.cad import kernel

    combine, clean, used, crossing = kernel._combine, kernel._is_clean, [], []

    def seems_to_cross(helps):
        def noted(kind, target, tools, fuzzy=0):
            used.append(fuzzy)
            result = combine(kind, target, tools, fuzzy)
            crossing.extend([] if fuzzy and helps else result)
            return result

        monkeypatch.setattr(kernel, "_combine", noted)

    def fails(*_):
        raise RuntimeError("no place")

    monkeypatch.setattr(kernel, "exact_bounds", fails)  # The second try must not need it.

    def checks(shapes, checked=(), faults=None):
        return clean(shapes, checked, faults) and not any(
            one is other for one in shapes for other in crossing
        )

    steps = [
        {"op": "extrude", "id": name, "profile": {"kind": "circle", "radius": 20}, "distance": 30}
        | {"placement": {"translation_mm": (x, 0, 0)}}
        for name, x in (("one", 0), ("other", 25))
    ]
    steps.append({"op": op, "id": "both", "target": "one", "tools": ["other"]})
    right = kernel._volume(solids(*steps))
    monkeypatch.setattr(kernel, "_is_clean", checks)
    seems_to_cross(True)
    notes = {}
    found = kernel.evaluate(load_recipe(recipe(*steps)), notes)
    assert kernel._volume(found) == pytest.approx(right, rel=1e-6)
    assert notes["retries"] == [{"step": "both", "tolerance_mm": 0.01}]
    assert used == [0, 0.01]
    used.clear()
    seems_to_cross(False)
    with pytest.raises(CadError) as refused:
        kernel.evaluate(load_recipe(recipe(*steps)), notes)
    assert (refused.value.code, refused.value.step_id) == ("self_intersection", "both")
    assert notes["retries"] == [] and used == [0, 0.01]


@pytest.mark.parametrize("deep", [0.0001, 0.005, 0.02, 0.1, 1])
@pytest.mark.parametrize("place", ["beside", "through", "edge"])
def test_second_try_never_hides_a_real_crossing(deep, place):
    """A hollow that reaches out through the skin by less or more than the second try joins.

    At the edge of the cut the join alone closed up to 0.02 mm, and the result passed every check.
    """
    from build123d import Location, Solid
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Solid

    from ves.cad import kernel

    skin = Solid.make_box(100, 100, 100)
    if place == "edge":
        hollow = Solid.make_sphere(6, angle1=-90).moved(Location((94 + deep, 50, 50)))
    else:
        hollow = Solid.make_box(50, 50, 50).moved(Location((50 + deep, 25, 25)))
    made, builder = TopoDS_Solid(), BRep_Builder()
    builder.MakeSolid(made)
    builder.Add(made, skin.shells()[0].wrapped)
    builder.Add(made, hollow.shells()[0].wrapped.Reversed())
    at = {"beside": (-10, -10, -10), "through": (80, 10, 10), "edge": (80, 10, 10)}[place]
    tool = Solid.make_box(40, 40, 40).moved(Location(at))
    cut = {"op": "cut", "id": "both", "target": "one", "tools": ["other"]}
    step = load_recipe(recipe(box("one"), box("other"), cut)).steps[-1]
    bodies = {"one": [Solid(made)], "other": [tool]}
    alarm = CadError("self_intersection", "The solid intersects itself or another solid")
    notes = {"retries": []}
    with pytest.raises(CadError) as refused:
        kernel._joined_again(step, bodies, notes, (), alarm)
    assert refused.value is alarm and notes["retries"] == []


FLAT = {"at": (0, 60, 0)}


def evaluate_with_notes(*steps):
    from ves.cad.kernel import evaluate

    notes = {}
    return evaluate(load_recipe(recipe(*steps)), notes), notes


def depth_at(part, x, z, face=50) -> float:
    """How far the skin lies below the flat face at y = 50, looking straight in."""
    from build123d import Axis

    hits = part.find_intersection_points(Axis((x, 500, z), (0, -1, 0)))
    return face - max(point.Y for point, _ in hits)


def test_crease_line_on_a_flat_face_has_the_stated_shape():
    block = box("skin", (400, 100, 200), (0, 0, -100))
    (part,), notes = evaluate_with_notes(block, crease_line(**FLAT))

    def size(at):
        near = min(1.0, at / 60)
        return 0.01 + 0.99 * math.sin(PI / 2 * near)

    # Every section is a triangle, 55 mm wide and 5 mm deep times the size there.
    ends = simpson(lambda at: 55 * 5 / 2 * size(at) ** 2, 0, 60)
    taken = 2 * ends + (280 - 120) * 55 * 5 / 2
    assert 400 * 100 * 200 - part.volume == pytest.approx(taken, rel=0.01)
    (crease,) = notes["crease_lines"]
    assert crease["step"] == "crease" and crease["length_mm"] == pytest.approx(280)
    assert crease["deepest_mm"] == pytest.approx(5, abs=0.15)
    for (x, z), depth in {(0, 15): 5, (0, 35): 2.5, (0, -3): 0, (0, 60): 0, (139, 3): 0}.items():
        assert depth_at(part, x, z) == pytest.approx(depth, abs=0.2)


def test_crease_line_can_lie_on_the_left_and_have_a_round_bottom():
    block = box("skin", (400, 100, 200), (0, 0, -100))
    (part,), _ = evaluate_with_notes(block, crease_line(side="left", bottom_radius=20, **FLAT))
    assert depth_at(part, 0, -15) == pytest.approx(5, abs=0.2)
    assert depth_at(part, 0, 15) == pytest.approx(0, abs=1e-6)
    # A round of 20 mm rises by 3 * 3 / 2 / 20 mm on 3 mm. Between sharp walls it would be 0.69.
    rise = depth_at(part, 0, -15) - (depth_at(part, 0, -12) + depth_at(part, 0, -18)) / 2
    assert rise == pytest.approx(0.225, abs=0.05)


@pytest.mark.parametrize(("turn", "side"), [(35, "left"), (35, "right"), (0, "right")])
def test_crease_line_keeps_its_depth_where_the_skin_beside_it_is_curved(turn, side):
    """Beside a shoulder the flank turns away or is a little hollow. The depth counts from there."""

    def out(z):
        if not turn:
            return 50 - 3 * math.exp(-(((z - 20) / 25) ** 2))
        slope = math.tan(math.radians(turn))
        return 50 - slope * (max(0, z + 40) ** 2 / 160 if z < 40 else z)

    heights = [-100, -80, -60, -40, -20, 0, 20, 40, 60, 80, 100]
    curve = {"kind": "spline", "through": [(out(z), z) for z in heights[1:-1]]}
    rest = [(-90, 100), (-90, -100), (out(-100), -100)]
    segments = [{**curve, "to": (out(100), 100)}, *({"kind": "line", "to": at} for at in rest)]
    skin = {
        "op": "extrude",
        "id": "skin",
        "profile": {"kind": "curve", "start": rest[-1], "segments": segments},
        "distance": 400,
        "placement": {"translation_mm": (-200, 0, 0), "rotation_xyzw": (0.5, 0.5, 0.5, 0.5)},
    }
    line = crease_line(side=side, depth=6, run_out_width=60, **FLAT)
    (before,), _ = evaluate_with_notes(skin)
    (part,), notes = evaluate_with_notes(skin, line)
    way = 1 if side == "right" else -1
    for across, depth in {15: 6, 30: 4.5, 45: 3, 60: 1.5}.items():
        z = way * across
        found = depth_at(part, 0, z) - depth_at(before, 0, z)
        assert found == pytest.approx(depth, abs=0.2)
    assert notes["crease_lines"][0]["follows_skin"]


@pytest.mark.parametrize("bend", [0.5, 5])
def test_crease_line_crosses_a_line_where_the_skin_bends_a_little(bend):
    """At a small angle to that line, other tools were cut wrongly without an error."""
    lean = 100 * math.tan(math.radians(bend))
    ridge = [(-50, -100), (50 - lean, -100), (50, 0), (50 - lean, 100), (-50, 100)]
    skin = {
        "op": "extrude",
        "id": "skin",
        "profile": {"kind": "polygon", "points": ridge},
        "distance": 400,
        "placement": {"translation_mm": (-200, 0, 0), "rotation_xyzw": (0.5, 0.5, 0.5, 0.5)},
    }
    line = crease_line({"kind": "line", "to": (140, 10)}, **FLAT)
    line["line"]["start"] = (-140, -10)
    (part,), notes = evaluate_with_notes(skin, line)
    assert part.is_valid
    (crease,) = notes["crease_lines"]
    assert 4.8 < crease["deepest_mm"] < 6.45
    # Where the walls are straight the hollow is wrong beside its bottom, and the report says so.
    from build123d import Vector

    way, errors = Vector(140, 10).normalized(), []
    for along in range(-75, 76, 15):
        for across in range(1, 55, 3):
            x, z = along * way.X - across * way.Y, along * way.Y + across * way.X
            stated = 5 * (across / 15 if across < 15 else (55 - across) / 40)
            skin_at = 50 - abs(z) * lean / 100
            errors.append(abs(depth_at(part, x, z, skin_at) - stated))
    assert max(errors) == pytest.approx(crease["largest_error_mm"], abs=0.25)
    assert crease["follows_skin"] == (crease["largest_error_mm"] < 0.25)


def test_crease_line_that_does_not_fit_names_the_cause():
    block = box("skin", (400, 100, 200), (0, 0, -100))
    for text, changes in {
        "reaches past the edge of the part or into an opening": {"run_out_width": 200},
        "fade_length must be at most 140.0 mm": {"fade_length": 150},
        "goes through the part": {"depth": 101},
        "bottom radius must be below": {"bottom_radius": 500},
    }.items():
        assert text in fails("invalid_crease", block, crease_line(**{**FLAT, **changes}))
    bend = {"kind": "arc", "through": (0, 20), "to": (30, 0)}
    tight = crease_line(bend, side="left", fade_length=20, **FLAT)
    tight["line"]["start"] = (-30, 0)
    assert "bends towards the hollow" in fails("invalid_crease", block, tight)
    corner = [{"kind": "line", "to": (0, 0)}, {"kind": "line", "to": (140, 40)}]
    assert "has a corner" in fails("invalid_crease", block, crease_line(*corner, **FLAT))


def test_crease_line_is_built_another_way_if_a_result_fails(monkeypatch):
    from ves.cad import kernel

    block, tried, build = box("skin", (400, 100, 200), (0, 0, -100)), [], kernel._crease_tool

    def fails_first(crease, count):
        tried.append((count, crease.tip, crease.follows))
        if len(tried) < 3:
            raise CadError("invalid_crease", f"number {len(tried)}")
        return build(crease, count)

    monkeypatch.setattr(kernel, "_crease_tool", fails_first)
    assert len(solids(block, crease_line(**FLAT))) == 1
    assert tuple(tried) == kernel.CREASE_TRIES[:3]
    monkeypatch.setattr(kernel, "CREASE_TRIES", kernel.CREASE_TRIES[:2])
    tried.clear()
    assert "number 1" in fails("invalid_crease", block, crease_line(**FLAT))


def polygon(x, y, half) -> dict:
    return {
        "kind": "polygon",
        "points": [(x + a * half, y + b * half) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))],
    }


ISLAND_BLOCK = {"size": (80, 60, 10)}


def test_recess_leaves_its_islands_standing():
    block, islands = box(**ISLAND_BLOCK), [polygon(-15, 0, 6), polygon(12, 3, 5)]
    upright = recess(size=(60, 40), islands=islands)
    assert volume(block, upright) == pytest.approx(48000 - 3 * (2400 - 144 - 100), rel=1e-9)

    def area(z):
        inset = 2 * z / math.tan(PI / 3)  # the recess gets narrower further in, an island wider
        return (60 - inset) * (40 - inset) - (12 + inset) ** 2 - (10 + inset) ** 2

    leaning = recess(size=(60, 40), islands=islands, wall_angle_rad=PI / 3)
    assert volume(block, leaning) == pytest.approx(48000 - simpson(area, 0, 3), rel=1e-6)


def test_recess_rounds_the_borders_of_its_islands():
    block, islands = box(**ISLAND_BLOCK), [polygon(0, 0, 8)]
    shape = {"size": (60, 40), "islands": islands}
    sharp = volume(block, recess(**shape))
    rim, foot = (volume(block, recess(**shape, **{f"{n}_radius": 1})) for n in ("rim", "foot"))
    # A square round along a straight border takes or leaves r * r * (1 - pi / 4). The borders are
    # 200 and 64 mm long; the corners change that by a few mm.
    along = 264 * (1 - PI / 4)
    assert sharp - rim == pytest.approx(along, rel=0.03)
    assert foot - sharp == pytest.approx(along, rel=0.03)


def test_recess_island_keeps_the_skin_of_a_curved_side():
    ring = {"kind": "circle", "radius": 60}
    island = {"kind": "circle", "radius": 25}
    roll = {
        "op": "extrude",
        "id": "roll",
        "profile": {"kind": "circle", "radius": 300},
        "distance": 400,
        "placement": {"translation_mm": (-200, 0, 0), "rotation_xyzw": (0.5, 0.5, 0.5, 0.5)},
    }
    press = {
        **recess(target="roll", depth=8, islands=[island], wall_angle_rad=math.radians(75)),
        "profile": ring,
        "placement": {"translation_mm": (0, 300, 0), "rotation_xyzw": (H, 0, 0, H)},
        "rim_radius": 1,
        "foot_radius": 2,
    }
    (part,) = solids(roll, press)
    assert part.is_valid
    for x, z, depth in ((0, 0, 0), (15, 10, 0), (42, 0, 8), (0, 42, 8), (0, 63, 0)):
        skin = math.sqrt(300**2 - z**2)
        assert depth_at(part, x, z, skin) == pytest.approx(depth, abs=0.01)


def test_recess_refuses_islands_without_room():
    block = box(**ISLAND_BLOCK)

    def refused(*islands, **changes):
        shape = {"size": (60, 40), "islands": list(islands), **changes}
        return fails("invalid_recess", block, recess(**shape))

    assert "Island 0 is 1.00 mm from the outline" in refused(polygon(0, 0, 19))
    assert "Island 0 is 1.50 mm from island 1" in refused(polygon(-9, 0, 5), polygon(2.5, 0, 5))
    # The same islands with leaning walls or a round need more room at the floor.
    leaning = refused(polygon(0, 0, 16), wall_angle_rad=PI / 4)
    assert "4.00 mm from the outline" in leaning and "needs 8.00 mm" in leaning
    assert "needs 5.00 mm" in refused(polygon(0, 0, 16), foot_radius=1.5)
    for islands in ([polygon(35, 0, 3)], [polygon(0, 0, 9), polygon(0, 0, 3)]):
        assert "must lie inside the outline and outside the other" in refused(*islands)
    oval = {"kind": "ellipse", "x_radius": 12, "y_radius": 6}
    assert "draw an ellipse as a closed_spline" in refused(oval, wall_angle_rad=PI / 3)


def test_recess_islands_count_as_points_and_take_no_corner():
    circle = [(9 * math.cos(PI * i / 100), 9 * math.sin(PI * i / 100)) for i in range(200)]
    many = recess(size=(60, 40), islands=[{"kind": "polygon", "points": circle}] * 16)
    more = [
        {**many, "id": f"press-{i}", "target": f"press-{i - 1}" if i else "box"} for i in (0, 1)
    ]
    assert "the limit is 4096" in fails("invalid_recipe", box(**ISLAND_BLOCK), *more)
    bent = {
        "kind": "curve",
        "start": (0, 0),
        "segments": [
            {"kind": "line", "to": (9, 0)},
            {"kind": "corner", "radius": 1},
            {"kind": "line", "to": (9, 9)},
            {"kind": "line", "to": (0, 0)},
        ],
    }
    text = fails("invalid_recipe", box(**ISLAND_BLOCK), recess(size=(60, 40), islands=[bent]))
    assert "a corner can only be used in a loft section" in text


def straight(*points) -> dict:
    return {"start": points[0], "segments": [{"kind": "line", "to": p} for p in points[1:]]}


def sheet(**changes) -> dict:
    """A flat plate of 300 x 200 mm and 1 mm, its drawn side at z = 0."""
    return {
        "op": "sheet",
        "id": "sheet",
        "outline": {"kind": "rectangle", "width": 300, "height": 200},
        "thickness": 1,
        **changes,
    }


def rib(*points, **changes) -> dict:
    return {
        "kind": "rib",
        "line": straight(*points),
        "width": 25,
        "depth": 5,
        "ramp": 14,
        **changes,
    }


def heights_at(part, x, y) -> list[float]:
    from build123d import Axis

    return sorted(p.Z for p, _ in part.find_intersection_points(Axis((x, y, -500), (0, 0, 1))))


def test_flat_sheet_has_its_outline_holes_and_thickness():
    holes = [
        {"kind": "circle", "radius": 20, "center": [80, 0]},
        {"kind": "rectangle", "width": 30, "height": 10, "center": [-60, 20]},
    ]
    (part,), notes = evaluate_with_notes(sheet(holes=holes))
    assert part.volume == pytest.approx(300 * 200 - math.pi * 400 - 300, rel=1e-6)
    assert heights_at(part, 0, 0) == pytest.approx([-1, 0], abs=1e-6)
    (found,) = notes["sheets"]
    assert found["smallest_radius_mm"] is None and found["largest_error_mm"] < 1e-6
    assert found["assumptions"] == []
    (above,) = solids(sheet(thickness=2, thickness_side="above"))
    assert heights_at(above, 0, 0) == pytest.approx([0, 2], abs=1e-6)


def test_later_pressings_of_a_sheet_replace_earlier_ones():
    pressings = [
        rib((-140, 0), (140, 0)),
        rib((0, -90), (0, 90)),
        {
            "kind": "panel",
            "profile": {"kind": "circle", "radius": 30, "center": [90, 0]},
            "depth": -8,
            "ramp": 16,
        },
        {"kind": "ring", "center": [-90, 0], "radius": 40, "width": 25, "depth": 6, "ramp": 14},
    ]
    (part,), notes = evaluate_with_notes(sheet(pressings=pressings))
    # Both ribs, their crossing, the panel, the ring and the rib that is left inside the ring.
    for x, y, height in (
        (45, 0, 5),
        (0, 50, 5),
        (0, 0, 5),
        (90, 0, -8),
        (-90, 40, 6),
        (-90, 0, 5),
        (60, 70, 0),
    ):
        assert heights_at(part, x, y)[-1] == pytest.approx(height, abs=0.1), (x, y)
    # Half the depth is reached at half the width.
    assert heights_at(part, 45, 12.5)[-1] == pytest.approx(2.5, abs=0.1)
    (found,) = notes["sheets"]
    assert found["largest_error_mm"] < 0.2 and 0.95 < found["thinnest_mm"] <= 1
    assert found["smallest_radius_mm"] > 1 and found["grid_mm"] == 3.5


def test_a_large_sheet_is_found_at_the_crest_of_its_rib():
    """The kernel's search for a line through the sheet missed one side there: "has a gap"."""
    half = [(842, 300), (857, 682), (395, 714)]
    outline = [*half, (0, 716), *((-x, y) for x, y in reversed(half))]
    (part,), notes = evaluate_with_notes(
        sheet(
            outline={"kind": "polygon", "points": outline},
            pressings=[rib((300, 546), (300, 666), ramp=12)],
        )
    )
    (found,) = notes["sheets"]
    assert found["largest_error_mm"] < 0.1
    assert 0.98 < found["thinnest_mm"] <= found["thickest_mm"] < 1.02


def test_a_sheet_is_measured_at_the_corners_of_its_panels():
    """The border has a corner there, and the height is furthest off on a spot of a few mm."""
    panel = {
        "kind": "panel",
        "profile": {"kind": "rectangle", "width": 80, "height": 60, "center": [3, 2]},
        "depth": 6,
        "ramp": 12,
    }
    (part,), notes = evaluate_with_notes(sheet(pressings=[panel]))
    worst = 0
    for beyond_x, beyond_y in itertools.product(range(-3, 4), repeat=2):
        if max(beyond_x, beyond_y) > 0:
            off = math.hypot(max(beyond_x, 0), max(beyond_y, 0))
        else:
            off = max(beyond_x, beyond_y)
        share = 0.5 - off / 12
        height = 6 * share**2 * (3 - 2 * share)
        seen = heights_at(part, 43 + beyond_x, 32 + beyond_y)[-1]
        worst = max(worst, abs(seen - height))
    (found,) = notes["sheets"]
    assert 0.1 < worst < 0.5
    assert found["largest_error_mm"] > worst - 0.01
    (assumed,) = found["assumptions"]
    assert "come out rounder" in assumed and f"{found['largest_error_mm']:.2f} mm" in assumed
    x, y = found["largest_error_at_mm"]
    assert math.hypot(abs(x - 3) - 40, abs(y - 2) - 30) < 12
    # A press rounds such a corner too, but not by any amount.
    with pytest.raises(CadError, match=r"off the stated height.*Round the corner of the panel"):
        evaluate_with_notes(sheet(pressings=[{**panel, "depth": 30, "ramp": 45}]))


def test_sheet_follows_a_line_along_and_one_across_and_its_placement():
    step = sheet(
        along={
            "start": [-150, 0],
            "segments": [{"kind": "arc", "through": [0, 20], "to": [150, 0]}],
        },
        across=straight((-100, 0), (100, 40)),
        pressings=[rib((0, -80), (0, 80))],
    )
    (part,) = solids(step)
    assert heights_at(part, 0, 0)[-1] == pytest.approx(20 + 20 + 5, abs=0.1)
    assert heights_at(part, 145, 90)[-1] == pytest.approx(38 + 1.36, abs=0.1)
    # The thickness is square to the sheet, so it is more along Z.
    low, high = heights_at(part, 0, 0)
    assert high - low == pytest.approx(math.hypot(1, 0.2), abs=0.01)
    turned = {"translation_mm": [5, 6, 7], "rotation_xyzw": [0, 0, math.sqrt(0.5), math.sqrt(0.5)]}
    (moved,) = solids({**step, "placement": turned})
    assert heights_at(moved, 5, 6)[-1] == pytest.approx(45 + 7, abs=0.1)
    assert moved.volume == pytest.approx(part.volume, rel=1e-6)


@pytest.mark.parametrize(
    ("changes", "text"),
    [
        ({"holes": [{"kind": "circle", "radius": 20, "center": [140, 0]}]}, "reaches the outline"),
        ({"along": straight((-100, 0), (100, 0))}, "but the outline"),
        ({"along": straight((-150, 0), (0, 0), (150, 20))}, "corner"),
        ({"across": straight((-100, 0), (100, 500))}, "at most 65 degrees"),
        ({"pressings": [rib((-90, 0), (90, 0), width=10)]}, "above its ramp"),
        ({"pressings": [rib((-90, 0), (90, 0), depth=30)]}, "a ramp of at least 21.0 mm"),
        ({"pressings": [rib((-90, 0), (90, 0), ramp=8)], "thickness": 3}, "towards its thickness"),
    ],
)
def test_sheet_that_cannot_be_built_names_the_cause(changes, text):
    assert text in fails("invalid_sheet", sheet(**changes))


def test_sheet_recipe_refuses_a_pressing_without_depth():
    with pytest.raises(CadError, match="must not be zero"):
        load_recipe(recipe(sheet(pressings=[rib((-90, 0), (90, 0), depth=0)])))


def test_sums_along_the_border_agree_with_a_face_cut_at_its_knots(monkeypatch):
    from ves.cad import kernel

    line = {
        "start": [-150, 0],
        "segments": [{"kind": "arc", "through": [0, 20], "to": [150, 0]}],
    }
    placement = {"translation_mm": [400, -300, 250]}
    holes = [{"kind": "circle", "radius": 30, "center": [40, 20]}]
    monkeypatch.setattr(kernel, "SHEET_GAP_MM", 40.0)
    (part,) = solids(sheet(along=line, holes=holes, placement=placement))
    found = []
    for limit in (10**9, 1):
        monkeypatch.setattr(kernel, "MANY_PATCHES", limit)
        kernel._KNOWN_PROPERTIES.clear()
        found.append(kernel._properties(part))
    kernel._KNOWN_PROPERTIES.clear()
    (volume, centre, area), (other, middle, size) = found
    assert other == pytest.approx(volume, rel=1e-6) and size == pytest.approx(area, rel=1e-7)
    assert middle == pytest.approx(centre, abs=1e-3)


def test_a_wall_too_low_to_see_is_measured():
    """Two tops 0.0001 mm apart leave such a wall; cutting it into equal parts did not come back."""
    from ves.cad.kernel import evaluate

    bow = [[x, 40 * (1 - (x / 480) ** 2)] for x in range(-440, 441, 40)]
    low = {
        "kind": "curve",
        "start": [-480, -300],
        "segments": [
            {"kind": "line", "to": [480, -300]},
            {"kind": "line", "to": [480, 0]},
            {"kind": "spline", "through": bow[::-1], "to": [-480, 0]},
            {"kind": "line", "to": [-480, -300]},
        ],
    }
    high = {"kind": "rectangle", "width": 1200, "height": 300, "center": [0, 150]}
    (solid,) = evaluate(
        load_recipe(
            recipe(
                {"op": "extrude", "id": "low", "profile": low, "distance": 700},
                {"op": "extrude", "id": "high", "profile": high, "distance": 699.9999},
                {"op": "union", "id": "both", "target": "low", "tools": ["high"]},
            )
        )
    )
    assert solid.volume == pytest.approx((960 * 300 + 1200 * 300) * 700, rel=1e-6)


def test_a_gap_in_the_border_of_a_face_counts_only_where_it_is(monkeypatch):
    """The kernel counts it times the way to one side of the face. Two files of one part with a
    crease and a door opening then differed by more than the round trip allows."""
    import numpy as np
    from build123d import Edge, Face, Vector
    from OCP.BRep import BRep_Builder
    from OCP.collections import Array1_double, Array1_gp_Pnt2d, Array1_int
    from OCP.Geom2d import Geom2d_BSplineCurve
    from OCP.gp import gp_Pnt2d

    from ves.cad import kernel

    arc = Edge.make_three_point_arc(
        *(Vector(900 * math.cos(a), 900 * math.sin(a), 0) for a in (0, 0.5, 1))
    )
    face = Face.extrude(arc, (0, 0, 500))
    low = next(edge for edge in face.edges() if edge.center().Z < 1e-9)
    ends = [kernel.BRepAdaptor_Curve2d(low.wrapped, face.wrapped).Value(at) for at in (0, 1)]
    poles, knots, times = Array1_gp_Pnt2d(1, 2), Array1_double(1, 2), Array1_int(1, 2)
    for i, end in enumerate(ends):
        poles.SetValue(i + 1, gp_Pnt2d(end.X(), end.Y() + 0.01))
        knots.SetValue(i + 1, float(i))
        times.SetValue(i + 1, 2)
    # The face lies below 0 in this direction, so the line now lies 0.01 mm outside of it.
    line = Geom2d_BSplineCurve(poles, knots, times, 1)
    BRep_Builder().UpdateEdge(low.wrapped, line, face.wrapped, 0.02)
    assert kernel._is_simple(face)
    area, volume, _ = kernel._simple_sums(face, np.zeros(3))
    assert area == pytest.approx(900 * 500.01, rel=1e-12)
    assert abs(volume) == pytest.approx(900 * 900 * 500.01 / 3, rel=1e-12)
    # A border that is really open is not closed in silence.
    monkeypatch.setattr(kernel, "SIMPLE_GAP_MM", 0.005)
    assert kernel._simple_sums(face, np.zeros(3)) is None


def test_simple_faces_with_splines_around_them_are_measured_exactly():
    """A cone with a wavy cut through it, in halves: together they are the whole cone."""
    import numpy as np
    from build123d import Cone, Location, Plane, Polyline, Pos, Spline, extrude, make_face

    from ves.cad import kernel

    place = Location(Plane(origin=(5, 6, 7), x_dir=(1, 2, 3), z_dir=(3, 0, -1)))
    cone = Cone(30, 10, 50)
    wave = Spline(*[(x, 4 * math.sin(x / 7)) for x in range(-40, 41, 2)])
    block = extrude(
        Pos(0, 0, -40)
        * make_face([wave, *Polyline(wave @ 1, (40, 60), (-40, 60), wave @ 0).edges()]),
        80,
    )
    halves = [(place * part).solids()[0] for part in (cone & block, cone - block)]
    found = [kernel._properties(half) for half in halves]
    assert any(kernel._is_simple(face) for half in halves for face in half.faces())
    volume = math.pi * 50 / 3 * (900 + 300 + 100)
    assert sum(own[0] for own in found) == pytest.approx(volume, rel=1e-9)
    middle = sum(own[0] * own[1] for own in found) / volume
    assert np.allclose(middle, kernel._properties((place * cone).solids()[0])[1], atol=1e-6)
