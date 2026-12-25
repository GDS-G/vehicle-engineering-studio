"""Side drawings that look slightly down: depth must not become height."""

import copy
import importlib.util
import json
import math
from pathlib import Path

import pytest

from ves.contracts import VehicleConcern
from ves.generators import build, outlines, tilt, vehicle
from ves.generators.blueprint import Blueprint
from ves.generators.concerns import concerns
from ves.generators.curves import built_line, spline

FIXTURE = Path(__file__).parents[2] / "fixtures/generators/invented-traced-sedan.json"

STEP = 90


def drawn(data, plan, degrees):
    """The same car as a side drawing shows it: the outermost of 20 lines along the surface."""
    traced, slope = plan.body.traced, math.tan(math.radians(degrees))
    ahead = plan.placed.size("wheelbase") / 2
    data = copy.deepcopy(data)
    lines = []
    for i in range(21):
        y = traced.half * i / 20
        line = [traced.moved(x, z, y) for run in traced.fine for x, z in run[::6]]
        lines.append((y, list(zip(line, line[1:] + line[:1], strict=True))))

    def beyond(at):
        up, down = traced.top(at), traced.bottom(at)
        for y, pieces in lines:
            cut = [
                a[1] + (b[1] - a[1]) * (at - a[0]) / (b[0] - a[0])
                for a, b in pieces
                if (a[0] - at) * (b[0] - at) <= 0 and a[0] != b[0]
            ]
            for i in range(12 if len(cut) > 1 else 0):
                level = min(cut) + (max(cut) - min(cut)) * i / 11
                out = abs(slope) * min(y, traced.width(at, level))
                up, down = max(up, level + out), min(down, level - out)
        return up - traced.top(at), down - traced.bottom(at)

    shown = []
    for x, z in data["outlines"]["side"]["points"]:
        at = min(max(x + ahead, traced.tail + 4), traced.nose - 4)
        low, top = traced.bottom(at), traced.top(at)
        up, down = beyond(at)
        share = min(max((z - low) / (top - low), 0), 1)
        shown.append([x, z + up * share + down * (1 - share)])
    data["outlines"]["side"]["points"] = shown
    for name, line in data["outlines"].items():
        if line["view"] == "side" and name != "side":
            line["points"] = [
                [x, z - slope * traced.width(x + ahead, z)] for x, z in line["points"]
            ]
    return data


def tilted(data, degrees, error):
    data = copy.deepcopy(data)
    for line in data["outlines"].values():
        if line["view"] == "side":
            line["tilt"] = {"degrees": degrees, "error_degrees": error}
    return build.plan(Blueprint.model_validate(data))


def stations(traced):
    # Not the ends, where the underside turns up into the bumpers.
    return range(int(traced.tail) + 450, int(traced.nose) - 450, STEP)


@pytest.mark.parametrize("degrees", [3.5, -5.0])
def test_depth_is_taken_out_of_the_heights(degrees, car_with_doors):
    straight = build.plan(Blueprint.model_validate(car_with_doors))
    seen = drawn(car_with_doors, straight, degrees)
    before = build.plan(Blueprint.model_validate(seen))
    after = tilted(seen, degrees, 0.3)
    true = straight.body.traced

    def off(plan):
        found = plan.body.traced
        return max(
            max(abs(found.top(x) - true.top(x)), abs(found.bottom(x) - true.bottom(x)))
            for x in stations(true)
        )

    assert off(before) > 15
    assert off(after) < 5
    for name in ("front-door", "rear-door", "quarter"):
        found, wanted = (p.placed.outlines[name].points for p in (after, straight))
        assert max(abs(a[1] - b[1]) for a, b in zip(found, wanted, strict=True)) < 2
    record = after.record()["side_view_tilt"]
    assert record["corrected"] and record["bottom_mm"] > 40 and record["top_mm"] > 5
    assert math.copysign(1, record["moved"]["front-door"]) == math.copysign(1, degrees)
    assert 0 < record["smoothed_mm"] <= 3
    # Roof and sill lie at different distances from the middle, and move by different amounts.
    assert record["bottom_mm"] > 2 * record["top_mm"]
    listed = [c for c in concerns(after) if c["code"] == "height_uncertain"]
    assert not [c for c in concerns(after) if c["id"] == "tilt-side"]
    # Whatever is still more than 10 mm off is listed, and not by too little.
    found = after.body.traced
    for x in range(int(true.tail) + 50, int(true.nose) - 50, 15):
        away = abs(found.bottom(x) - true.bottom(x))
        assert abs(found.top(x) - true.top(x)) < 10
        covers = [c for c in listed if c["box_mm"][0] <= x <= c["box_mm"][3]]
        assert away < 10 or away < max((c["value"]["amount"] for c in covers), default=0), x
    for c in listed:
        VehicleConcern.model_validate(c)


def rising(data, slope, length):
    """The same car with an underside that rises by another slope towards the tail."""
    raw = json.loads(FIXTURE.read_text("utf-8"))["outlines"]["side"]["points"]
    side, height = data["outlines"]["side"]["points"], slope * length
    for i in range(80, 116):
        x, z = raw[i]
        rise = min(max(slope * (length - 3560 - x), 0.0), height)
        side[i] = [x, z + (rise if z < 217 else height * max(0.0, (600 - z) / 383))]
    return data


@pytest.mark.parametrize(
    ("rise", "degrees"), [((0.12, 700), 5.0), ((0.3, 450), 5.0), (None, 9.0), (None, 12.0)]
)
def test_steep_view_keeps_the_body_and_lists_what_is_off(rise, degrees, car_with_doors):
    data = rising(car_with_doors, *rise) if rise else car_with_doors
    straight = build.plan(Blueprint.model_validate(data))
    after = tilted(drawn(data, straight, degrees), degrees, 0.3)
    assert {"frame", "body"} <= after.recipes.keys() and after.tilt.corrected
    true, found = straight.body.traced, after.body.traced
    listed = [c for c in concerns(after) if c["code"] == "height_uncertain"]
    for x in range(int(true.tail) + 50, int(true.nose) - 50, 15):
        away = abs(found.bottom(x) - true.bottom(x))
        covers = [c for c in listed if c["box_mm"][0] <= x <= c["box_mm"][3]]
        assert away < 10 or away < max((c["value"]["amount"] for c in covers), default=0), x


def test_correction_that_gives_no_body_goes_back_to_the_last_that_does(car_with_doors):
    straight = build.plan(Blueprint.model_validate(car_with_doors))
    data = drawn(car_with_doors, straight, 5.0)
    for line in data["outlines"].values():
        if line["view"] == "side":
            line["tilt"] = {"degrees": 5.0, "error_degrees": 0.3}
    blueprint, first = Blueprint.model_validate(data), []

    def trace(fit):
        first.append(fit)
        return build._traced(fit) if len(first) == 1 else None

    kept, seen = tilt.straightened(blueprint, trace)
    assert kept.outlines == blueprint.outlines
    assert seen.stopped and seen.unsettled_mm > 40 and seen.top_mm == seen.bottom_mm == 0
    made = build.plan(Blueprint.model_validate(data))
    made.tilt = seen
    [found] = [c for c in concerns(made) if c["id"] == "tilt-unfinished"]
    VehicleConcern.model_validate(found)
    assert found["value"]["amount"] == pytest.approx(seen.unsettled_mm, abs=1)


@pytest.mark.parametrize("without", ["side", "front-door"])
def test_side_line_without_a_tilt_beside_others_is_named(without, car_with_doors):
    data = copy.deepcopy(car_with_doors)
    for name, line in data["outlines"].items():
        if line["view"] == "side" and name != without:
            line["tilt"] = {"degrees": 3.5, "error_degrees": 0.3}
    made = build.plan(Blueprint.model_validate(data))
    [found] = [c for c in concerns(made) if c["id"] == "tilt-alone"]
    VehicleConcern.model_validate(found)
    assert without in found["unclear"] and found["value"]["amount"] > 40


def test_uncertain_tilt_is_left_alone_and_named(car_with_doors):
    straight = build.plan(Blueprint.model_validate(car_with_doors))
    made = tilted(car_with_doors, 2.0, 1.5)
    assert made.placed.outlines["side"].points == straight.placed.outlines["side"].points
    [found] = [c for c in concerns(made) if c["id"] == "tilt-side"]
    VehicleConcern.model_validate(found)
    assert "used as drawn" in found["assumed"]
    # The angle may be all wrong, so the larger of angle and error counts.
    assert found["value"]["amount"] == pytest.approx(math.tan(math.radians(2)) * 905, abs=2)


def test_known_straight_view_stays_as_drawn(car_with_doors):
    straight = build.plan(Blueprint.model_validate(car_with_doors))
    made = tilted(car_with_doors, 0.05, 0.1)
    assert made.placed.outlines == {
        k: o.model_copy(update={"tilt": made.placed.outlines[k].tilt})
        for k, o in straight.placed.outlines.items()
    }
    assert not made.tilt.corrected
    assert not [c for c in concerns(made) if c["id"] == "tilt-side"]
    assert straight.record()["side_view_tilt"] is None


def test_tilt_of_another_view_is_not_corrected_and_named(car_with_doors):
    front = car_with_doors["outlines"]["cabin"] | {"use": "silhouette", "x": None}
    car_with_doors["outlines"]["from-front"] = front
    before = build.plan(Blueprint.model_validate(car_with_doors))
    front["tilt"] = {"degrees": 1.0, "error_degrees": 0.2}
    made = build.plan(Blueprint.model_validate(car_with_doors))
    assert made.recipes["body"]["steps"] == before.recipes["body"]["steps"]
    [found] = [c for c in concerns(made) if c["id"] == "tilt-from-front"]
    VehicleConcern.model_validate(found)
    assert found["view"] == "front" and found["value"]["amount"] > 40


@pytest.mark.parametrize("known", [False, True])
def test_front_view_tells_how_high_the_side_view_should_be(known, car_with_doors):
    straight = build.plan(Blueprint.model_validate(car_with_doors))
    seen = drawn(car_with_doors, straight, 4.0)
    lines = seen["outlines"]
    points = lines["cabin"]["points"]
    low, high = min(z for _, z in points), max(z for _, z in points)
    side = car_with_doors["outlines"]["side"]["points"]
    first, last = min(z for _, z in side), max(z for _, z in side)
    points = [[y, first + (z - low) * (last - first) / (high - low)] for y, z in points]
    lines["from-front"] = lines["cabin"] | {"use": "silhouette", "x": None, "points": points}
    # No written height, so the front view gives it.
    for name in ("height", "ground_clearance"):
        if name in seen["dimensions"]:
            seen["dimensions"][name]["basis"] = "derived"
    made = tilted(seen, 4.0, 0.3) if known else build.plan(Blueprint.model_validate(seen))
    assert made.body.traced.high == pytest.approx(last, abs=1)
    assert made.body.traced.low == pytest.approx(first, abs=1)
    found = [c for c in concerns(made) if c["id"] == "side-against-front"]
    assert len(found) == (not known)
    for c in found:
        VehicleConcern.model_validate(c)
        assert "part of it is depth" in c["unclear"] and c["value"]["amount"] > 50


def test_side_line_is_followed_beside_the_centre_plane_too(car_with_doors):
    straight = build.plan(Blueprint.model_validate(car_with_doors))
    after = tilted(drawn(car_with_doors, straight, 3.5), 3.5, 0.3)
    for made in (straight, after):
        traced = made.body.traced
        ys = [y for y in outlines._slices(traced.half) if 0 <= y < 500]
        for run, fine in zip(traced.runs, traced.fine, strict=True):
            for y in ys if len(run) > 2 else ():
                wanted = [traced.moved(*p, y) for p in fine]
                line = built_line([traced.moved(*p, y) for p in run])
                assert outlines._far(wanted, line)[0] <= 5
        # A smooth surface through the sections does not reach past nose and tail.
        ys = outlines._slices(traced.half)
        for setback in traced.setbacks:
            surface = spline(ys, [setback(y) for y in ys], flat=True)
            assert min(surface(y) for y in range(0, 900, 5)) > -0.01


def test_hood_of_a_tilted_drawing_keeps_points_for_the_sides(car_with_doors):
    """Every point was spent on the centre plane, and the finished hood sank by 10 mm beside it."""
    straight = build.plan(Blueprint.model_validate(car_with_doors))
    data = drawn(car_with_doors, straight, 3.5)
    for line in data["outlines"].values():
        if line["view"] == "side":
            line["tilt"] = {"degrees": 3.5, "error_degrees": 0.3}
    traced = build.plan(Blueprint.model_validate(data)).body.traced
    [hood] = [r for r in traced.runs if abs(r[0][0] - r[-1][0]) > 1000 and r[0][1] < r[-1][1] < 950]
    most = outlines.SIDE_POINTS // (outlines.SKIN_SLICES + outlines.ROOM_SLICES[-1])
    assert len(hood) >= 4
    assert sum(map(len, traced.runs)) < most - outlines.SLICE_ENDS  # Some are still left.


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_car_from_a_tilted_drawing_is_built(car_with_doors, tmp_path):
    straight = build.plan(Blueprint.model_validate(car_with_doors))
    data = drawn(car_with_doors, straight, 3.5)
    for line in data["outlines"].values():
        if line["view"] == "side":
            line["tilt"] = {"degrees": 3.5, "error_degrees": 0.3}
    report = vehicle.build_vehicle(
        Blueprint.model_validate(data), tmp_path / "out", 1500, lambda *_: None
    )
    assert [c["sentence"] for c in report["checks"] if c["result"] != "pass"] == []
    assert report["result"] == "pass"
    (text,) = (c["sentence"] for c in report["changed"] if c["code"] == "side_view_tilt")
    assert "3.5 degrees" in text and "smooth" in text
