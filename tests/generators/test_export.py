"""The view of the finished parts follows their surfaces, and overlaps are found."""

import importlib.util
import json
import math
import struct
from pathlib import Path

import pytest

from ves.generators.export import GLB, export


@pytest.mark.cad
def test_view_lies_within_a_millimetre_of_the_surface(tmp_path):
    from build123d import Cylinder, export_brep

    solid = Cylinder(500, 100).solids()[0]
    export_brep(solid, tmp_path / "part.brep")
    folder = tmp_path / "view"
    folder.mkdir()
    export({"part": tmp_path / "part.brep"}, folder, 120)

    data = (folder / GLB).read_bytes()
    (size,) = struct.unpack_from("<I", data, 12)
    document = json.loads(data[20 : 20 + size])
    (mesh,) = document["meshes"]
    points = set()
    for piece in mesh["primitives"]:
        accessor = document["accessors"][piece["attributes"]["POSITION"]]
        view = document["bufferViews"][accessor["bufferView"]]
        start = 28 + size + view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        for i in range(accessor["count"]):
            x, y, _ = struct.unpack_from("<3f", data, start + 12 * i)
            if math.hypot(x, y) > 0.499:
                points.add(round(math.degrees(math.atan2(y, x)), 2) % 360)
    # A step of 7.2 degrees leaves 1 mm between the straight edge and the circle.
    angles = sorted(points)
    steps = [(b - a) % 360 for a, b in zip(angles, [*angles[1:], angles[0]], strict=True)]
    assert max(steps) < 7.5


@pytest.mark.cad
def test_overlap_that_the_kernel_misses_is_looked_for_again(monkeypatch):
    from build123d import Box, Pos

    from ves.generators import measure

    asked, real = [], measure._common

    def common(a, b, slack):
        asked.append(slack)
        return real(a, b, slack) if slack else 0.0

    monkeypatch.setattr(measure, "_common", common)
    box = Box(10, 10, 10)
    assert measure._shared_volume(box, Pos(5, 0, 0) * box) == pytest.approx(500, abs=0.1)
    assert measure._shared_volume(box, Pos(20, 0, 0) * box) == 0
    assert asked == [0.0, measure.SLACK_MM] * 2


@pytest.mark.cad
def test_welded_part_is_looked_at_a_second_time(monkeypatch):
    """Parts that touch on purpose have no gap that would show an overlap. The bar between rear
    window and trunk is one, and the kernel can miss what two such parts share."""
    from build123d import Box, Pos

    from ves.generators import build, measure

    monkeypatch.setattr(measure, "_common", lambda a, b, slack: 0.0)  # It finds nothing.
    body, bar = Box(200, 200, 30), Box(100, 40, 10)
    limit = build.TOUCH_MM3
    welded = measure._overlap(body, Pos(0, 0, 20) * bar, limit)
    assert welded == {"overlap_mm3": pytest.approx(0, abs=limit), "doubt": None}
    sunk = measure._overlap(body, Pos(0, 0, 17) * bar, limit)
    assert sunk["overlap_mm3"] == pytest.approx(100 * 40 * 3, rel=0.05)
    assert -50 <= sunk["at"][0] <= 50 and 12 <= sunk["at"][2] <= 15


@pytest.mark.cad
def test_doubt_of_the_second_look_is_never_a_pass(monkeypatch):
    from build123d import Box, Pos

    from ves.buildrules import lines
    from ves.generators import measure

    def unsure(one, two, limit):
        return lines.Look([], 0.0, 0.0, "Too many triangles")

    monkeypatch.setattr(lines, "second_look", unsure)
    box = Box(10, 10, 10)
    assert measure._overlap(box, Pos(10, 0, 0) * box, 10.0)["doubt"] == "Too many triangles"
    # What the kernel itself finds needs no second look.
    assert "doubt" not in measure._overlap(box, Pos(5, 0, 0) * box, 10.0)


@pytest.mark.cad
def test_part_beside_a_bump_is_not_taken_for_far_away():
    """The kernel's tight box ends at 1.2 mm where this skin reaches 6.7 mm."""
    from build123d import Box, Pos, Vector, extrude

    from ves.generators import measure

    path = Path(__file__).parents[1] / "buildrules/test_build_near.py"
    spec = importlib.util.spec_from_file_location("near_skins", path)
    skins = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(skins)
    skin = skins.uneven_skin(3.3, 12, 2)
    top = max(skin.position_at(k / 600, k / 600).Z for k in range(310, 330))
    assert top > 6 and skin.bounding_box().max.Z < 2
    low, high = measure._box(skin)[2]
    assert low <= 0 and top <= high <= 12.01
    solid = extrude(skin, 5, Vector(0, 0, -1)).solid()
    over = Pos(159, 159, top + measure.NEAR_MM - 3 + 5) * Box(100, 100, 10)
    # By the tight box they lie more than NEAR_MM apart, and their true distance was never taken.
    gap = measure._parts_gap(measure._Part(solid), measure._Part(over))
    assert gap == pytest.approx(measure.NEAR_MM - 3, abs=0.3)


@pytest.mark.cad
@pytest.mark.parametrize("sides", [0, 1, 3])
def test_gap_without_a_neighbour_at_some_places_is_not_good(sides):
    """The gap of a panel was good if one single place of its edge could be read."""
    from build123d import Box, Pos

    from ves.generators import build, measure
    from ves.generators.body_shape import PANEL_GAP_MM, Gap

    wide = 2 * PANEL_GAP_MM
    body = Box(1600, 1600, 20) - Box(600 + wide, 400 + wide, 40)
    right, left = (Pos(x, 0) * Box(500, 1700, 40) for x in (550, -550))
    for cut in (right, left, Pos(0, 500) * Box(1700, 600, 40))[:sides]:
        body -= cut
    shapes = {"hood": Box(600, 400, 20).solids()[0], "body": body}
    line = {"facing": [0, 0, 1], "depth_mm": 10.0, "corners": 4, "inward_bends": 0}
    line |= {"others": ["body"]}
    found = measure._whole_edge(
        shapes, "hood", line, {"leaning": 0, "faces": 1, "within_degrees": 45.0}
    )
    checks = build._whole_gap("hood", found, Gap())
    assert [round(c["measured"], 2) for c in checks] == [3.0, 3.0]
    assert {c["result"] for c in checks} == {"not_measured" if sides else "pass"}
    if sides:
        assert "places no other part lies beside the edge" in checks[0]["reason"]


@pytest.mark.cad
def test_skin_that_leans_far_is_told_from_the_edges_of_its_sheet():
    """The upper part of a door leans more than 45 degrees, and its edges look outward too."""
    from build123d import Plane, Polyline, Vector, extrude, make_face

    from ves.generators import measure

    skin = [(0, 0), (0, 600), (-300, 800), (-420, 830)]  # Upright, then 56 and 76 degrees.
    # One millimetre behind it.
    inner = [(-420.243, 829.03), (-300.41, 799.072), (-1, 599.465), (-1, 0)]
    section = make_face(Plane.XZ * Polyline(*skin, *inner, close=True))
    sheet = extrude(section, 900).solids()[0]
    found = measure._skin_faces(sheet, [1, 0, 0])
    assert (found["faces"], found["leaning"]) == (3, 0) and 76 < found["within_degrees"] < 90
    sheet_found = found["sheet"]
    assert sheet_found["least"]["value"] == pytest.approx(1.0, abs=0.01)
    assert sheet_found["places"] == sheet_found["places_measured"] > 3
    turned = [f for f in sheet.faces() if f.normal_at().get_angle(Vector(1, 0, 0)) < 90]
    chosen = [
        f for f in turned if f.normal_at().get_angle(Vector(1, 0, 0)) <= found["within_degrees"]
    ]
    assert all(f.area > 1e5 for f in chosen) and len(chosen) == 3


@pytest.mark.cad
def test_sheet_that_was_moved_one_way_is_thin_where_it_leans():
    """The inner side is the outer one moved straight in, as the inner side of a door is."""
    from build123d import Plane, Polyline, extrude, make_face

    from ves.generators import build, measure

    skin = [(0, 0), (0, 600), (-346.4, 800)]  # Upright, then 60 degrees.
    inner = [(x - 1, z) for x, z in reversed(skin)]
    sheet = extrude(make_face(Plane.XZ * Polyline(*skin, *inner, close=True)), 900).solids()[0]
    found = measure._skin_faces(sheet, [1, 0, 0])
    assert (found["faces"], found["leaning"]) == (2, 0)
    check, _ = build._sheet_checks({"front-door-left": found})
    assert check["result"] == "fail" and check["measured"] == pytest.approx(0.5, abs=0.01)
    assert check["at"][2] > 600


@pytest.mark.cad
def test_sheet_that_is_too_thick_is_not_passed_over():
    from build123d import Box, Pos

    from ves.generators import build, measure

    def checked(sheet):
        return build._sheet_checks({"hood": measure._skin_faces(sheet, [0, 0, 1])})

    # Two millimetres everywhere: no face is told as the skin of a sheet, and both checks say so.
    whole = checked(Box(400, 400, 2).solids()[0])
    assert [c["result"] for c in whole] == ["not_measured"] * 2 and all(c["reason"] for c in whole)
    # A thicker strip below a good sheet is measured.
    strip = (Box(400, 400, 1) + Pos(150, 0, -1) * Box(60, 400, 2)).solids()[0]
    least, largest = checked(strip)
    assert least["result"] == "pass" and least["places"] == least["places_measured"]
    assert (largest["result"], largest["measured"]) == ("fail", pytest.approx(2.5, abs=0.01))


@pytest.mark.cad
def test_place_without_an_inner_side_is_counted():
    """Deeper than any sheet, so that nothing is found behind the skin there."""
    from build123d import Box, Pos

    from ves.generators import build, measure

    sheet = (Box(400, 400, 1) + Pos(150, 0, -10) * Box(60, 400, 20)).solids()[0]
    found = measure._skin_faces(sheet, [0, 0, 1])["sheet"]
    assert 0 < found["places_measured"] < found["places"]
    assert {c["result"] for c in build._sheet_checks({"hood": {"sheet": found}})} == {
        "not_measured"
    }
