"""Written sizes stand above drawings. All data is invented."""

import copy
import itertools
import json
import math
from pathlib import Path

import pytest
from project import project_outlines, specification

from ves.generators import build, outlines
from ves.generators.blueprint import Blueprint, drawn_sizes, find_conflicts
from ves.generators.concerns import concerns
from ves.generators.curves import built_line
from ves.generators.fit import fitted
from ves.generators.inputs import Inputs
from ves.generators.vehicle import project_blueprint
from ves.outline import curve

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures/generators/invented-traced-sedan.json"


@pytest.fixture
def car():
    return json.loads(FIXTURE.read_text("utf-8"))


def stretched(data, view, along=1.0, across=1.0):
    data = copy.deepcopy(data)
    for line in data["outlines"].values():
        if line["view"] == view:
            line["points"] = [[a * along, b * across] for a, b in line["points"]]
    return data


def side(blueprint):
    [line] = blueprint.traced("silhouette", "side").values()
    return line.points


def test_outline_that_fits_stays_as_it_was_drawn(car):
    given = Blueprint.model_validate(car)
    same, moved = fitted(given)
    # Its front view is a little wider at the hood than the plan, and the front view counts.
    far = {m.place for m in moved if abs(m.used_mm - m.drawn_mm) >= 1.5}
    assert far <= {"width at hood", "width at cabin"}
    for a, b in zip(side(same), side(given), strict=True):
        assert abs(a[0] - b[0]) < 1 and abs(a[1] - b[1]) < 1


def test_drawing_of_the_wrong_size_is_moved_and_the_wheels_stay(car):
    data = stretched(stretched(car, "side", 1.004, 0.99), "plan", 1.004, 0.99)
    given = Blueprint.model_validate(data)
    fit, moved = fitted(given)
    sizes = drawn_sizes(fit)
    assert sizes["length"] == pytest.approx(4780, abs=1)
    assert sizes["height"] == pytest.approx(1440, abs=1)
    assert sizes["body_width"] == pytest.approx(1810, abs=0.1)
    assert max(p[0] for p in side(fit)) == pytest.approx(930, abs=1)
    # Between the axles nothing moves along the vehicle.
    pairs = zip(side(given), side(fit), strict=True)
    assert all(a[0] == b[0] for a, b in pairs if -2790 <= a[0] <= 0)
    found = {(m.view, m.place): m for m in moved}
    assert found["side", "roof"].drawn_mm == pytest.approx(1425.6, abs=1)
    assert found["side", "roof"].used_mm == 1440
    assert found["plan", "widest place"].scale == pytest.approx(1 / 0.99, abs=1e-4)
    listed = build.plan(given).record()["moved_to_written_sizes"]
    assert {m["size"] for m in listed} >= {"length", "height", "body_width"}


def test_curve_through_the_sections_reaches_the_written_width(car):
    made = build.plan(Blueprint.model_validate(car))
    axle, room = made.placed.size("wheelbase") / 2, made.placed.size("tyre_diameter") / 2 + 40
    arches = [((x, room - 40), room) for x in (axle, -axle)]
    # The widest place above a wheel is cut away, so it does not count.
    assert made.body.traced.reached(arches) == pytest.approx(905, abs=0.05)


def test_written_width_is_reached_at_a_station(car_with_doors):
    """Between two stations a curve through the widths rises higher than the built skin does.

    A body made to reach the written width there came out 1.6 mm too narrow.
    """
    made = build.plan(Blueprint.model_validate(car_with_doors))
    traced, arches = made.body.traced, outlines._arches(made.inputs["body"])
    assert traced.reached(arches) == pytest.approx(905, abs=0.05)
    stations = [x for x in traced.xs if traced.tail < x < traced.nose]
    heights = range(int(traced.low) + 10, int(traced.belt), 10)

    def widest(xs):
        free = [
            (x, z) for x in xs for z in heights if all(math.dist((x, z), c) > r for c, r in arches)
        ]
        return max(traced.width(*p) for p in free)

    assert widest(stations) == pytest.approx(905, abs=0.05)
    assert widest([(a + b) / 2 for a, b in itertools.pairwise(stations)]) > 905.5


def test_nose_and_tail_are_one_place_in_both_views(car):
    """The side drawing loses 90 mm of its nose, the plan drawing does not."""
    side, plan = (
        next(v for v in car["outlines"].values() if (v["use"], v["view"]) == ("silhouette", name))
        for name in ("side", "plan")
    )
    side["points"] = [[0.9 * x if x > 0 else x, z] for x, z in side["points"]]
    for name in ("front_overhang", "rear_overhang"):
        car["dimensions"][name]["basis"] = "derived"
    made, moved = fitted(Blueprint.model_validate(car))
    lines = {o.view: o for o in made.outlines.values() if o.use == "silhouette"}
    ends = [
        [end(p[0] for p in lines[view].points) for end in (min, max)] for view in ("side", "plan")
    ]
    assert ends[0] == pytest.approx(ends[1], abs=1)
    assert ends[0][1] - ends[0][0] == pytest.approx(4780, abs=1)
    assert {m.view for m in moved if m.place == "nose"} == {"side", "plan"}


def test_line_is_the_one_that_the_kernel_makes():
    """Few points far apart, where the line of the drawing window lies almost 1 mm beside it."""
    points = [(-2479.0, 882.0), (-2514.0, 688.0), (-2470.0, 496.0), (-2358.0, 331.0)]
    points.append((-2213.0, 195.0))
    build123d = pytest.importorskip("build123d")
    for count in (3, 4, 5):
        made = build123d.Edge.make_spline([build123d.Vector(*p, 0) for p in points[:count]])
        for x, z in built_line(points[:count]):
            assert made.distance_to(build123d.Vertex(x, z, 0)) < 0.001


def test_openings_move_with_their_view(car):
    given = Blueprint.model_validate(stretched(car, "side", 1.0, 0.99))
    fit, _ = fitted(given)
    before = Blueprint.model_validate(car).traced("opening", "side")
    assert before
    for name, line in fit.traced("opening", "side").items():
        for a, b in zip(before[name].points, line.points, strict=True):
            assert a[1] == pytest.approx(b[1], abs=2)


def test_overhangs_that_do_not_add_up_give_way_to_the_length(car):
    car["dimensions"]["length"]["value"] = 4880.0
    fit, _ = fitted(Blueprint.model_validate(car))
    xs = [p[0] for p in side(fit)]
    assert max(xs) - min(xs) == pytest.approx(4880, abs=1)
    assert max(xs) / (-2790 - min(xs)) == pytest.approx(930 / 1060, abs=0.01)


def test_size_that_was_read_from_the_drawing_moves_nothing(car):
    for found in car["dimensions"].values():
        found["basis"] = "derived"
    given = Blueprint.model_validate(stretched(car, "side", 1.01, 0.98))
    found, moved = fitted(given)
    assert {m.size for m in moved} == {"front_view"}
    assert side(found) == side(given)


def test_outline_far_from_the_written_size_is_listed_and_no_fault(car):
    """The written size counts, so the vehicle is right and only the drawing is off."""
    car["dimensions"]["length"]["value"] = 5180.0
    made = build.plan(Blueprint.model_validate(car))
    far = [m for m in made.moved if abs(m.used_mm - m.drawn_mm) > build.CHANGE_LIMIT_MM]
    assert {(m.view, m.size) for m in far} == {("side", "length"), ("plan", "length")}
    assert [c for c in build._change_checks(made) if "nose" in c["check"]] == []
    assert len(made.record()["moved_to_written_sizes"]) >= len(far)


@pytest.mark.cad
def test_solid_from_drawings_of_the_wrong_size_meets_the_written_sizes(car, tmp_path):
    pytest.importorskip("build123d")
    data = stretched(stretched(car, "side", 1.004, 0.99), "plan", 1.004, 0.99)
    report = build.build(Blueprint.model_validate(data), tmp_path / "car", 900)
    checks = {c["check"]: c for c in report["checks"]}
    for name, size in (("length", 4780), ("body_width", 1810), ("height", 1440)):
        found = checks[f"body: {name}"]
        assert found["expected"] == size and found["tolerance"] == 1.0
        assert found["result"] == "pass", found
    assert [c for c in report["checks"] if c["result"] == "fail"] == []


def with_a_waist(car):
    """The plan outline is 4% narrower beside the cabin. The view from the front shows no such
    thing, because the cabin keeps its width there."""
    [plan] = [
        v for v in car["outlines"].values() if (v["use"], v["view"]) == ("silhouette", "plan")
    ]
    plan["points"] = [
        [x, y * (1 - 0.04 * math.exp(-(((x + 1500) / 500) ** 2)))] for x, y in plan["points"]
    ]
    seen = {k: v for k, v in car["outlines"]["cabin"].items() if k != "x"}
    return seen | {"use": "silhouette", "view": "front"}


def half_widths_seen(made):
    traced = made.body.traced
    heights = [traced.low + 60 + 50 * i for i in range(24)]
    return {
        z: max(traced.wanted(x, z) for x in traced.xs if traced.top(x) > z)
        for z in heights
        if z < traced.face.reach
    }


def test_cabin_is_not_narrower_where_the_plan_has_a_waist(car):
    before = build.plan(Blueprint.model_validate(car)).body.traced
    with_a_waist(car)
    after = build.plan(Blueprint.model_validate(car)).body.traced
    [station] = [w.x for w in before.walls if w.reach > before.belt + 100]
    high = before.belt + 250
    assert after.wanted(station, high) == pytest.approx(before.wanted(station, high), abs=2)
    # Below the belt the plan counts, but not at a station that is drawn from the front.
    assert after.wanted(station, 700) == pytest.approx(before.wanted(station, 700), abs=2)
    for name in ("cabin", "hood"):
        car["outlines"][name]["basis"] = "proposed"
    after = build.plan(Blueprint.model_validate(car)).body.traced
    assert after.wanted(station, 700) < 0.97 * before.wanted(station, 700)


@pytest.mark.parametrize("scale", [1.0, 0.9, 1.1])
def test_body_fills_the_front_view_and_stays_in_it(car, scale):
    """Whatever the sections say: here they are drawn too narrow or too wide above the belt."""
    seen = with_a_waist(car)
    car["outlines"]["from-the-front"] = seen
    cabin = car["outlines"]["cabin"]
    cabin["points"] = [[y * scale if z > 1000 else y, z] for y, z in cabin["points"]]
    made = build.plan(Blueprint.model_validate(car))
    face = made.body.traced.face
    for z, half in half_widths_seen(made).items():
        assert half == pytest.approx(face.half(z), abs=3), z
    corrected = {a.name for a in made.inputs["body"].assumptions}
    assert ("width_corrected_to_the_front_view" in corrected) or scale == 1.0


def test_front_view_alone_gives_the_shape_of_the_cabin(car):
    seen = with_a_waist(car)
    car["outlines"] = {k: v for k, v in car["outlines"].items() if v["use"] != "section"}
    car["outlines"]["from-the-front"] = seen
    made = build.plan(Blueprint.model_validate(car))
    assumed = {a.name: a.value for a in made.inputs["body"].assumptions}
    assert "from-the-front" in assumed["section"]


def test_bulge_anywhere_is_seen_from_the_front(car):
    car["outlines"]["from-the-front"] = with_a_waist(car)
    made = build.plan(Blueprint.model_validate(car))
    right = {name: p.drawn for name, p in build._seen_places(made).items()}
    checks = build._seen_checks(made, right)
    assert [c["result"] for c in checks] == ["pass", "pass"]
    [name] = [n for n, p in build._seen_places(made).items() if not p.up and 700 < p.at < 730][:1]
    [worst] = [
        c
        for c in build._seen_checks(made, right | {name: right[name] + 40})
        if "largest" in c["check"]
    ]
    assert worst["result"] == "fail" and worst["body_is"] and worst["at"][0] is None


@pytest.mark.cad
def test_built_body_agrees_with_the_view_from_the_front(car, tmp_path):
    pytest.importorskip("build123d")
    car["outlines"]["from-the-front"] = with_a_waist(car)
    report = build.build(Blueprint.model_validate(car), tmp_path / "car", 900)
    checks = {c["check"]: c for c in report["checks"]}
    largest = checks["body: distance to the from-the-front outline, largest"]
    assert largest["result"] == "pass", largest
    assert largest["places_measured"] > 0.8 * largest["places"]
    assert [c for c in report["checks"] if c["result"] == "fail"] == []


@pytest.mark.parametrize("bumps", [1, 4, 12])
def test_uneven_hood_does_not_change_the_roof(car, bumps):
    """Skin and roof are made from the same slices, however many points the hood needs."""
    smooth = build.plan(Blueprint.model_validate(car))
    [line] = [
        v for v in car["outlines"].values() if (v["use"], v["view"]) == ("silhouette", "side")
    ]
    hood = [i for i, (x, z) in enumerate(line["points"]) if -200 < x < 850 and z > 600]
    for i in hood[:: max(1, len(hood) // bumps)][:bumps]:
        line["points"][i][1] += 3
    uneven = build.plan(Blueprint.model_validate(car))
    lofts = [{s["id"]: s for s in m.recipes["body"]["steps"]} for m in (smooth, uneven)]
    a, b = (len(found["skin-side"]["sections"]) for found in lofts)
    assert a == b == 17
    wide = [[s["placement"] for s in found["skin-width"]["sections"]] for found in lofts]
    assert wide[0] == wide[1]
    before, after = smooth.body.traced, uneven.body.traced
    for x in (-600, -300, 0, 300):
        for y in (0, 300, 550):
            assert after.upper(x, y) == pytest.approx(before.upper(x, y), abs=0.2)
        # The side bends in to a higher hood higher up, but beside the cabin it stays where it is.
        for z in (300, 700, 1000, 1300):
            assert after.width(x, z) == pytest.approx(before.width(x, z), abs=0.1)
    # Beside the hood the side follows it, by less than the hood has moved.
    beside = [(x, z) for x in range(900, 1700, 100) for z in range(600, 800, 20)]
    moved = max(abs(after.width(*p) - before.width(*p)) for p in beside)
    assert moved < 3.0


def measured_as_planned(made):
    request, controls = build._request(made, Path("unused"))
    found = {k: {} for k in ("heights", "walls", "depths", "points", "pairs")}
    found["skin"] = dict.fromkeys(request["skin"], 0.0)
    return found, request, controls


def test_section_that_nobody_traced_is_compared_and_never_fails(car):
    car["outlines"]["hood"]["basis"] = "proposed"
    made = build.plan(Blueprint.model_validate(car))
    found, request, controls = measured_as_planned(made)
    found["skin"] |= {k: 54.0 for k in found["skin"] if k.startswith("outline hood")}
    marked = [c for c in build._fit_checks(made, found, request, controls) if "hood" in c["check"]]
    assert marked and all(c["only_compared"] for c in marked)
    car["outlines"]["hood"]["basis"] = "traced"
    made = build.plan(Blueprint.model_validate(car))
    found, request, controls = measured_as_planned(made)
    found["skin"] |= {k: 54.0 for k in found["skin"] if k.startswith("outline hood")}
    checks = build._fit_checks(made, found, request, controls)
    assert any(c["result"] == "fail" and "only_compared" not in c for c in checks)


def test_deck_falls_to_its_edge_where_the_body_is_narrower_than_its_section(car):
    """The body is 6% narrower at the trunk than the section proposed there, and so is its deck."""
    hood = car["outlines"]["hood"]
    points = [[y, 1.08 * z] for y, z in hood["points"]]
    car["outlines"]["trunk"] = hood | {"x": -3400.0, "points": points, "basis": "proposed"}
    traced = build.plan(Blueprint.model_validate(car)).body.traced
    deck = traced.walls[0]
    assert deck.share < 0.97
    edge = deck.edge * deck.share
    assert traced.fall(deck.x, edge) == pytest.approx(deck.drop, abs=1)


def clicked(points, count):
    """The points a person would click: always the one furthest from the line so far."""
    points = [tuple(p) for p in points]
    far = max(range(len(points)), key=lambda i: math.dist(points[i], points[0]))
    chosen = [0, far]
    while len(chosen) < count:
        best = (0.0, 0)
        for a, b in zip(chosen, [*chosen[1:], len(points)], strict=True):
            start, end = points[a], points[b % len(points)]
            size = math.dist(start, end)
            for i in range(a + 1, b):
                x, z = points[i][0] - start[0], points[i][1] - start[1]
                away = abs(x * (end[1] - start[1]) - z * (end[0] - start[0])) / size
                best = max(best, (away, i))
        chosen = sorted([*chosen, best[1]])
    return [points[i] for i in chosen]


@pytest.mark.parametrize("count", [12, 15, 20, 30])
def test_a_few_clicked_points_without_corners_make_a_body_of_the_written_size(count):
    side = next(o for o in project_outlines() if o.slug == "side")
    points = clicked(side.points[:-1] if side.points[0] == side.points[-1] else side.points, count)
    line = side.model_copy(update={"points": points, "corners": []})
    others = [o for o in project_outlines() if o.slug != "side"]
    found = project_blueprint(
        specification(tyre_diameter_mm=670.0, tyre_width_mm=225.0), [line, *others], "clicked"
    )
    made = build.plan(found)
    assert made.failed == {}
    shape = made.body.traced
    assert (shape.nose, shape.tail) == pytest.approx((2325, -2455), abs=0.2)
    assert shape.high == pytest.approx(1440, abs=0.2)
    assert shape.low >= min(z for _, z in points) - outlines.DIP_MM - 1
    # Above the underside the body follows the smooth line through the clicked points.
    seen = curve(shape.ring, True, [])
    built = [p for run in shape.fine for p in run[:-1]]
    for x, z in seen:
        if z > 400 and -2300 < x < 2200:
            assert outlines.clearance((x, z), built) < 3


def test_rails_end_ahead_of_a_bumper_that_slants_in_below(car):
    """Only the lower corner of the rear is cut away, by up to 200 mm."""

    def stern(data):
        made = build.plan(Blueprint.model_validate(data))
        rail = next(s for s in made.recipes["frame"]["steps"] if s["id"] == "rear-rail-left")
        return made, rail

    _, usual = stern(car)
    points = car["outlines"]["side"]["points"]
    tail = min(x for x, _ in points)
    for p in points:
        if p[0] < tail + 900 and p[1] < 600:
            p[0] += 200 * (600 - p[1]) / 450 * (1 - (p[0] - tail) / 900)
    made, short = stern(car)
    assert usual != short
    shape = made.body.traced
    ends = [
        a for a in made.record()["parts"]["frame"]["assumptions"] if a["name"] == "structure_ends"
    ]
    assert ends and shape.tail + 260 < float(ends[0]["value"].split()[2])


def test_roof_hangs_from_the_highest_place_of_a_shaky_section(car):
    """Drawn 3 mm higher beside the middle, the roof still ends at the written height."""
    points = car["outlines"]["cabin"]["points"]
    for p in points:
        if 60 < p[0] < 250 and p[1] > 1300:
            p[1] += 3
    traced = build.plan(Blueprint.model_validate(car)).body.traced
    x = car["outlines"]["cabin"]["x"] + 2790 / 2
    heights = [traced.upper(x, 20.0 * i) for i in range(30)]
    assert max(heights) == pytest.approx(traced.top(x), abs=0.1)


def test_plan_outline_takes_the_width_of_a_drawn_section(car):
    section = next(o for o in car["outlines"].values() if o["use"] == "section" and o["x"] > 0)
    name = next(n for n, o in car["outlines"].items() if o is section)
    wide = max(y for y, _ in section["points"]) - 45
    section["points"] = [[y * wide / (wide + 45), z] for y, z in section["points"]]
    given = Blueprint.model_validate(car)
    made = build.plan(given)
    x = made.placed.outlines[name].x
    assert made.body.traced.plan(x) == pytest.approx(wide, abs=1)
    # The full width stays, and so do nose and tail.
    assert drawn_sizes(made.placed)["body_width"] == pytest.approx(1810, abs=0.5)
    [moved] = [m for m in made.moved if name in m.place]
    assert moved.used_mm == pytest.approx(wide, abs=0.5) and moved.used_mm < moved.drawn_mm - 15
    [conflict] = [c for c in find_conflicts(made.straight) if c.subject == f"section-{name}-plan"]
    assert "the section is used" in conflict.detail
    [listed] = [c for c in concerns(made, conflicts=[conflict]) if c["conflict"]]
    assert listed["conflict"] == conflict.subject and "wider on each side" in listed["unclear"]
    # One that nobody drew moves nothing.
    section["basis"] = "proposed"
    assert not [m for m in fitted(Blueprint.model_validate(car))[1] if name in m.place]


@pytest.mark.parametrize("body_type", ["three_box", "two_box", "van", "pickup"])
@pytest.mark.parametrize("without", ["", "silhouette", "section"])
def test_only_assumptions_that_shape_something_are_listed(car, body_type, without, monkeypatch):
    """What a drawing replaces is not listed as a guess. Another value then changes nothing."""
    car["body_type"] = body_type
    kept = {
        n: o
        for n, o in car["outlines"].items()
        if o["use"] != without or without == "silhouette" and o["view"] != "plan"
    }
    given = Blueprint.model_validate(car | {"outlines": kept})
    made, asked, real = build.plan(given), set(), Inputs.assume
    listed = {a.name for i in made.inputs.values() for a in i.assumptions}
    assert ("roof_crown" in listed) == (without == "section")
    assert ("nose_width_share" in listed) == (without == "silhouette")

    def assume(self, name, value, reason, unit="mm"):
        real(self, name, value, reason, unit)
        if name in listed or not isinstance(value, int | float):
            return value
        asked.add(name)
        return value * 1.03 + 2 * (unit == "mm")

    monkeypatch.setattr(Inputs, "assume", assume)
    assert build.plan(given).recipes == made.recipes
    assert len(asked) >= 7


def test_belt_is_measured_on_the_windows(car):
    car["dimensions"].pop("belt_height", None)
    ring = [[-1000, 960], [-1000, 1250], [-2200, 1250], [-2200, 960]]
    like = next(o for o in car["outlines"].values() if o["use"] == "silhouette")
    window = {"source": like["source"], "basis": "traced", "view": "side", "use": "opening"}
    car["outlines"]["glass"] = window | {"closed": True, "points": ring}
    made = build.plan(Blueprint.model_validate(car))
    [belt] = [a for a in made.inputs["body"].assumptions if a.name == "belt_height"]
    assert belt.value == pytest.approx(960, abs=1) and "opening glass" in belt.reason
