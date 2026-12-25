"""The view of the finished parts follows their surfaces, and overlaps are found."""

import json
import math
import struct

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
