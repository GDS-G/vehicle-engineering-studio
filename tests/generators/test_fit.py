"""Written sizes stand above drawings. All data is invented."""

import copy
import json
from pathlib import Path

import pytest

from ves.generators import build
from ves.generators.blueprint import Blueprint, drawn_sizes
from ves.generators.curves import built_line
from ves.generators.fit import fitted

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
    assert all(abs(m.used_mm - m.drawn_mm) < 1.5 for m in moved)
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
    assert build.plan(Blueprint.model_validate(car)).body.traced.reached() == pytest.approx(
        905, abs=0.05
    )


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
    assert fitted(given) == (given, [])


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
