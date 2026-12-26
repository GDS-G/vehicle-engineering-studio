"""Walls of a gap that stand square to the skin."""

import bisect
import itertools
import math

import pytest
from test_panels import planned, shared_line, with_panels

from ves.cad.recipe import Recipe
from ves.generators import fair, outlines, panels, square, vehicle
from ves.generators.blueprint import Blueprint
from ves.generators.body_shape import PANEL_GAP_MM


def falling_hood(data):
    """The front third of the hood falls away steeply towards the nose."""
    data = with_panels(data, "engine-bay")
    side = data["outlines"]["side"]

    def lower(x, z):
        if x > 480 and z > 700 and x < 800:
            return [x, z - 0.0012 * (x - 480) ** 2]
        if x >= 800 and z > 550:
            return [x, 550 + 0.05 * (z - 550)]
        return [x, z]

    # So low a nose has no room for the grille and the lamps.
    data["outlines"] = {k: v for k, v in data["outlines"].items() if k not in ("grille", "lamp")}
    # The same number of points, because the corners are counted.
    side["points"] = [lower(*p) for p in side["points"]]
    return data


def test_doors_are_cut_square_to_the_skin(car_with_trunk_open):
    made = planned(with_panels(car_with_trunk_open, "front-door", "rear-door"))
    for part, (seam, side) in made.panels.items():
        [tool] = [s for s in made.recipes[part]["steps"] if s["id"] == "seam"]
        assert tool["op"] == "loft" and tool["ruled"]
        ways = square.Ways(made.body, seam, side)
        for i, p in enumerate(ways.ring):
            out = panels.normal(made.body, seam, p, side)
            _, way = ways.at(p)
            # What is left of the gap between two walls that both run this way.
            assert PANEL_GAP_MM * math.sumprod(out, way) > 2.6, (part, i)
        assert not [a for a in made.inputs[part].assumptions if a.name == "edge_square_to_skin"]


def test_flat_hood_is_cut_straight_down(car_with_trunk_open):
    made = planned(with_panels(car_with_trunk_open, "engine-bay"))
    [tool] = [s for s in made.recipes["engine-bay"]["steps"] if s["id"] == "seam"]
    assert tool["op"] == "extrude"


def test_hood_that_falls_away_is_cut_square_to_the_skin(car_with_trunk_open):
    made = planned(falling_hood(car_with_trunk_open))
    [tool] = [s for s in made.recipes["engine-bay"]["steps"] if s["id"] == "seam"]
    assert tool["op"] == "loft"
    steps = {s["id"]: s for s in made.recipes["body"]["steps"]}
    assert steps["opening-engine-bay-wall"]["op"] == "loft"
    assert steps["opening-engine-bay"]["op"] == "extrude"  # Straight down inside the wall.


def test_walls_that_would_cross_lean_less(car_with_trunk_open):
    made = planned(with_panels(car_with_trunk_open, "rear-door"))
    [seam] = made.body.seams
    ways = square.Ways(made.body, seam, 1)
    ring = panels.set_back(made.body, seam.view, seam.ring, PANEL_GAP_MM / 2)
    # So deep that the walls meet before the lower plane.
    _, share = square.tool("t", ways, ring, 1500)
    assert share < 1
    _, share = square.tool("t", ways, ring, 60)
    assert share == 1


def test_panel_drawn_on_one_half_gives_two_parts(car_with_trunk_open):
    data = car_with_trunk_open
    drawn = data["outlines"]["windshield"]
    vent = [[-95, 200], [305, 200], [305, 450], [-95, 450]]
    data["outlines"] = {k: v for k, v in data["outlines"].items() if k != "engine-bay"}
    data["outlines"]["vent"] = {
        "view": "plan",
        "use": "panel",
        "panel": "other",
        "closed": True,
        "points": vent,
        "source": drawn["source"],
        "basis": drawn["basis"],
    }
    made = planned(data)
    [left], [right] = (
        [s["profile"]["points"] for s in made.recipes[f"vent-{side}"]["steps"] if s["id"] == "seam"]
        for side in ("left", "right")
    )
    assert min(y for _, y in left) > 0 > max(y for _, y in right)
    assert sorted((x, -y) for x, y in right) == [pytest.approx(p) for p in sorted(map(tuple, left))]
    seam, _ = made.panels["vent-right"]
    assert panels.on_skin(made.body, seam, (100, 300), -1)[1] == -300


def test_edge_has_points_where_the_skin_turns(car_with_trunk_open):
    made = planned(with_panels(car_with_trunk_open, "front-door"))
    [seam] = made.body.seams
    ring = panels.set_back(made.body, seam.view, seam.ring, PANEL_GAP_MM / 2)
    found = square._finer(panels._close_set(ring), set())
    skin = [panels.normal(made.body, seam, p, 1) for p in found]
    gaps = zip(found, found[1:], skin, skin[1:], strict=False)
    assert all(math.sumprod(n, m) > 0.997 or math.dist(p, q) < 10 for p, q, n, m in gaps)


def test_two_doors_on_one_line_get_one_step(car_with_trunk_open):
    data = shared_line(with_panels(car_with_trunk_open))
    made = planned(data)
    fields = [s["id"] for s in made.recipes["body"]["steps"] if s["id"].endswith("-field")]
    assert fields == ["step-doors-left-field", "step-doors-right-field"]
    doors = [s for s in made.body.seams if s.view == "side"]
    rings = [panels.set_back(made.body, "side", s.ring, -PANEL_GAP_MM / 2) for s in doors]
    [(group, both)] = square.joined(
        [(s, r) for s, r in zip([[d] for d in doors], rings, strict=True)]
    )
    assert group == doors
    # It covers both lines and nothing more than the two together.
    assert all(outlines.clearance(p, both) < 0.1 for ring in rings for p in ring)
    assert all(min(abs(outlines.clearance(p, r)) for r in rings) < 0.1 for p in both)


def test_lines_apart_or_in_two_strips_stay_apart():
    a = [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)]
    apart = [(x + 200, y) for x, y in a]
    assert square.joined([(["a"], a), (["b"], apart)]) == [(["a"], a), (["b"], apart)]
    cross = [(40.0, -20.0), (60.0, -20.0), (60.0, 80.0), (40.0, 80.0)]
    assert len(square.joined([(["a"], a), (["b"], cross)])) == 2
    beside = [(97.0, 0.0), (200.0, 0.0), (200.0, 80.0), (97.0, 80.0)]
    [(names, both)] = square.joined([(["a"], a), (["b"], beside)])
    assert names == ["a", "b"]
    assert abs(panels.area(both)) == pytest.approx(2 * (100 * 50 + 103 * 80 - 3 * 50))
    assert len(both) == 6


def test_long_recipe_loses_points_of_the_door_steps(car_with_trunk_open, monkeypatch):
    data = with_panels(car_with_trunk_open, "front-door", "rear-door")
    before = square._points_in(planned(data).recipes["body"]["steps"])
    monkeypatch.setattr(square, "MOST_POINTS", before - 100)
    made = planned(data)
    assert square._points_in(made.recipes["body"]["steps"]) <= before - 100
    [told] = [a for a in made.inputs["body"].assumptions if a.name == "cuts_leave_their_lines_by"]
    assert told.value in square.MISSED_MM[1:]
    Recipe.model_validate(made.recipes["body"])


def curves(section):
    """The curves of one plane in space, each as a function of the share of its length."""
    turned, moved = section["placement"]["rotation_xyzw"], section["placement"]["translation_mm"]
    rotation = turned_by(turned)
    at, found = section["profile"]["start"], []
    for piece in section["profile"]["segments"]:
        points = [at, *piece.get("through", []), piece["to"]]
        at = piece["to"]
        along = [0.0]
        for a, b in itertools.pairwise(points):
            along.append(along[-1] + math.dist(a, b))
        places = [p for part in fair.curve(points) for p in part]
        shares = [
            (s + (e - s) * k / (len(part) - 1)) / along[-1]
            for (s, e), part in zip(itertools.pairwise(along), fair.curve(points), strict=True)
            for k in range(len(part))
        ]

        def place(share, places=places, shares=shares):
            i = min(max(bisect.bisect_left(shares, share), 1), len(shares) - 1)
            wide = shares[i] - shares[i - 1]
            t = (share - shares[i - 1]) / wide if wide else 0.0
            p = [a + (b - a) * t for a, b in zip(places[i - 1], places[i], strict=True)]
            return [m + r[0] * p[0] + r[1] * p[1] for m, r in zip(moved, rotation, strict=True)]

        found.append((place, along[-1]))
    return found


def turned_by(q):
    x, y, z, w = q
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z)],
        [2 * (x * z - y * w), 2 * (y * z + x * w)],
    ]


def cut_edge(body, seam, tool):
    """Where the wall of a tool from the left meets the skin, seen from the side."""
    found = []
    for (low, size), (high, _) in zip(*(curves(s) for s in tool["sections"]), strict=True):
        for k in range(count := max(2, round(size / 12))):
            a, b = low(k / count), high(k / count)
            inside, outside = 0.0, 1.0
            for _ in range(16):
                t = (inside + outside) / 2
                p = [u + (v - u) * t for u, v in zip(a, b, strict=True)]
                if p[1] < panels.on_skin(body, seam, (p[0], p[2]), 1)[1]:
                    inside = t
                else:
                    outside = t
            found.append((p[0], p[2]))
    return found


def test_cut_meets_the_skin_on_the_line(car_with_trunk_open):
    """Between two points of a tool too: there the edge once left the line by 1.4 mm."""
    made = planned(shared_line(with_panels(car_with_trunk_open)))
    doors = [s for s in made.body.seams if s.view == "side"]
    steps_of = {part: {s["id"]: s for s in r["steps"]} for part, r in made.recipes.items()}
    lines = [
        (
            steps_of[f"{s.name}-left"]["seam"],
            panels.set_back(made.body, "side", s.ring, PANEL_GAP_MM / 2),
        )
        for s in doors
    ]
    rings = [panels.set_back(made.body, "side", s.ring, -PANEL_GAP_MM / 2) for s in doors]
    [(_, both)] = square.joined([([s], r) for s, r in zip(doors, rings, strict=True)])
    lines.append((steps_of["body"]["step-doors-left-field"], both))
    for tool, ring in lines:
        smooth = square._finer(panels._close_set(ring), {ring[i] for i in fair.sharp(ring)})
        smooth = [*smooth, smooth[0]]
        edge = cut_edge(made.body, doors[0], tool)
        # The most is where a crease of the skin crosses the line: 0.26 mm at the front door's
        # upper front corner, 0.24 before the side beside the hood changed. Everywhere else the
        # edge stays within 0.2 mm.
        off = sorted(fair.nearest(p, smooth)[0] for p in edge)
        assert off[-1] < 0.3 and off[-2] < 0.2, tool["id"]


@pytest.mark.cad
def test_car_with_a_falling_hood_keeps_its_gap(car_with_trunk_open, tmp_path):
    blueprint = Blueprint.model_validate(falling_hood(car_with_trunk_open))
    report = vehicle.build_vehicle(blueprint, tmp_path / "car", 3000)
    assert report["result"] == "pass", [c for c in report["checks"] if c["result"] != "pass"]
