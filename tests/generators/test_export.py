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
