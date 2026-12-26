"""A five-door hatchback as an AI client traced it. It was drawn for a rehearsal; no other fixture
has its shape. Everything about it is invented."""

import json
import math
from pathlib import Path

import pytest

from ves.generators import build, vehicle
from ves.generators.blueprint import Blueprint, better_station

FIXTURE = Path(__file__).parents[2] / "fixtures/generators/invented-traced-hatchback.json"
PLAIN = "body: distance to the side outline, largest"


@pytest.fixture
def car():
    return json.loads(FIXTURE.read_text("utf-8"))


def planned(car):
    return build.plan(Blueprint.model_validate(car))


def checked(car):
    return vehicle.quick_check(Blueprint.model_validate(car), plan=True)


def test_windows_drawn_inside_the_doors_are_not_called_missing(car):
    """Four builds said that the side windows are missing, while all doors had theirs."""
    found = checked(car)
    assert found.buildable
    assert [i.code for i in found.missing] == ["panel_left_out"]  # The tailgate, see below.
    assert {n for s in planned(car).body.seams for n in s.windows} == {
        "window-window-front-door",
        "window-window-rear-door",
    }


def test_car_without_side_windows_says_so_in_plain_words(car):
    del car["outlines"]["window-front-door"], car["outlines"]["window-rear-door"]
    [missing] = [i.sentence for i in checked(car).missing if "side windows" in i.sentence]
    assert missing.startswith("No window is drawn in the side view")
    assert ".x" not in missing and "_" not in missing


def test_tailgate_in_the_rear_view_is_said_before_the_build(car):
    [item] = checked(car).missing
    assert "tailgate is drawn in the rear view" in item.sentence
    assert "A window inside it is cut into the body" in item.sentence
    assert "Draw one closed line" not in item.sentence  # It is one already.
    listed = build.concerns(planned(car))
    assert "panel-open-tailgate" in {c["id"] for c in listed}


def test_places_beside_a_steep_rear_window_lie_on_the_body(car):
    """The roof edge is wider than the body at the height of a steep tailgate. A place taken from
    it hung in the air, and the finished body was called 100 mm too small."""
    made = planned(car)
    beside = [s.at for n, s in build._outline_spots(made).items() if "side@" in n and s.reduced]
    assert len(beside) >= 8  # Those below the hood line lie on the closed hood.
    for x, y, z in beside:
        assert y <= made.body.traced.wanted(x, z) - 15, (x, y, z)


def test_closed_panels_count_as_skin(car):
    """Hood and doors cover most of this car. Without them most of its lines went unmeasured."""
    made = planned(car)
    spots = build._outline_spots(made)
    parts = {s.part for n, s in spots.items() if "section-hood" in n and not s.why}
    assert parts == {"", "hood"}
    counts = build._unmeasured(made)
    for name, spot in spots.items():
        if spot.part:
            seam, _ = made.panels[spot.part]
            flat = (spot.at[0], spot.at[2] if seam.view == "side" else spot.at[1])
            assert build.outlines.clearance(flat, seam.ring) < -build.outlines.CUT_EDGE, name
    assert build._missing_checks(counts) == {}
    request, _ = build._request(made, Path("unused"))
    assert {s["part"] for s in request["skin"].values()} >= {"body", "hood", "rear-door-left"}
    del made.recipes["hood"]  # A part that failed shows no skin.
    assert "hood" not in {s.part for s in build._outline_spots(made).values()}


def test_left_half_of_a_hood_need_not_be_closed(car):
    """The format allows a left half that ends on the centre plane, so the build takes it."""
    closed = planned(car).recipes["hood"]
    car["outlines"]["hood"]["closed"] = False
    assert planned(car).recipes["hood"]["steps"] == closed["steps"]
    assert not [i for i in checked(car).missing if "hood" in i.sentence]
    points = car["outlines"]["hood"]["points"]
    car["outlines"]["hood"] |= {"points": [p for p in points if p[1] > 100], "corners": None}
    [item] = [i for i in checked(car).missing if "hood" in i.sentence]
    assert "is open" in item.sentence and "left half" in item.sentence


def test_missing_top_view_is_said_before_the_build(car):
    del car["outlines"]["plan-silhouette"]
    found = checked(car)
    [item] = [i for i in found.missing if "top view, so nobody knows" in i.sentence]
    assert item.field == "outline:plan" and found.buildable


@pytest.mark.parametrize("name, view", [("rear-window", "rear"), ("windscreen", "front")])
def test_window_that_nobody_drew_is_an_assumption(car, name, view):
    def added(car):
        return [i.sentence for i in checked(car).assumptions if "added" in i.sentence]

    assert added(car) == []
    del car["outlines"][name]
    [sentence] = added(car)
    assert "No drawing shows this window" in sentence and f"{view} view" in sentence


def test_better_place_for_a_section_is_named(car):
    """Front views do not say where along the vehicle a section lies."""
    blueprint = Blueprint.model_validate(car)
    assert better_station(blueprint, "section-hood") == 165.0
    said = [c.sentence for c in checked(car).conflicts if "section-hood" in c.sentence]
    assert said and all("fit this section best at x = 1445 mm" in s for s in said)
    car["outlines"]["section-hood"]["x"] = 400.0
    moved = better_station(Blueprint.model_validate(car), "section-hood")
    assert math.isclose(moved, 165.0, abs_tol=30)
    # A section that fits badly everywhere is a contradiction, and moving it does not help.
    line = car["outlines"]["section-hood"]
    line["points"] = [[y, 0.9 * z] for y, z in line["points"]]
    assert better_station(Blueprint.model_validate(car), "section-hood") is None


@pytest.mark.parametrize(
    "check, said",
    [
        ({"measured": 1861.04, "expected": 1860.0, "tolerance": 1.0}, "is 1861.04 mm, expected"),
        ({"measured": 1.113, "expected": 1.0, "tolerance": 0.1}, "is 1.11 mm, expected 1 mm"),
        ({"measured": -9.97, "expected": 0.0, "tolerance": 10.0}, "is -9.97 mm, expected"),
        ({"measured": 4.96, "at_least": 5.0}, "is 4.96 mm, at least 5 mm"),
        ({"measured": 1860.44, "expected": 1860.0, "tolerance": 1.0}, "is 1860.4 mm, expected"),
        ({"measured": 3.0, "expected": 3.0, "tolerance": 0.5}, "is 3 mm, expected"),
    ],
)
def test_a_value_just_past_its_limit_does_not_read_as_passed(car, check, said):
    check = {"check": "body: width", "result": "fail"} | check
    assert said in vehicle._describe(check, Blueprint.model_validate(car))["sentence"]


def test_failed_check_names_its_place(car):
    blueprint = Blueprint.model_validate(car)
    check = {"check": PLAIN, "result": "fail", "expected": 0.0, "tolerance": 10.0}
    check |= {"at": [-1576.0, 790.0, 1165.0], "body_is": "too small there"}
    said = vehicle._describe(check | {"measured": -14.2}, blueprint)["sentence"]
    assert said.endswith("at x -1576, y 790, z 1165")
    gone = vehicle._describe(check | {"measured": -100.0}, blueprint)["sentence"]
    assert "no skin within 100 mm of the drawn place, at x -1576" in gone and "-100 mm" not in gone
    seen = vehicle._describe(check | {"measured": 12.0, "at": [None, 700.0, 900.0]}, blueprint)
    assert seen["sentence"].endswith("at y 700, z 900")
    lost = {"check": "hood: gap to its neighbours, least", "result": "not_measured", "reason": "No"}
    assert vehicle._describe(lost, blueprint, {"hood": "Hood"})["sentence"].endswith(". No")


def test_gap_is_judged_along_the_whole_edge_as_in_the_build_rule(car):
    made = planned(car)
    places = build._seam_places(made, dict.fromkeys(made.recipes, ""))
    good = {n: {"to": "body", "gap_mm": 3.0, "step_mm": 0.0} for n in places}
    line = {"least": {"value": 1.9, "at_mm": [200.0, 670.0, 1300.0]}, "places": 900}
    line |= {"largest": {"value": 3.1, "at_mm": [0.0, 0.0, 0.0]}, "places_measured": 900}
    line |= {"lost": []}
    lines = {p: line for p in made.panels}

    def gaps(lines):
        checks = build._seam_checks(made, good, lines)
        return [c for c in checks if c["check"].startswith("front-door-left: gap")]

    least, largest = gaps(lines)
    assert (least["result"], largest["result"]) == ("fail", "pass")
    assert least["seam_at"] == [200.0, 670.0, 1300.0] and least["places"] == 900
    # A gap that is right where it could be read is not good while another place is not known.
    lost = [{"kind": "no_neighbour", "count": 300, "at_mm": [1.0, 2.0, 3.0]}]
    least, largest = gaps({p: line | {"places_measured": 600, "lost": lost} for p in lines})
    assert (least["result"], largest["result"]) == ("fail", "not_measured")
    assert largest["reason"] == (
        "At 300 of 900 places no other part lies beside the edge, first at x 1, y 2, z 3. "
        "This is a known limit of the builder, not a fault of the design"
    )
    # An edge that could not be read is not good, even if the places in between are.
    unread = {p: {"reason": "3 faces lean too far"} for p in made.panels}
    found = {c["check"].partition(", ")[2]: c["result"] for c in gaps(unread)}
    assert found["least"] == found["largest"] == "not_measured"
    assert found["least of the places that could be measured"] == "pass"
    one = next(n for n in good if n.startswith("front-door-left@") and "corner" not in n)
    good[one] = {"to": None, "gap_mm": None, "step_mm": None}
    found = {c["check"].partition(", ")[2]: c for c in gaps(unread)}
    beside = found["least of the places that could be measured"]
    assert beside["result"] == "not_measured" and beside["reason"].startswith("At 1 places")


def test_parts_are_measured_without_a_body(car):
    """A body that came out broken left every other part unmeasured."""
    made = planned(car)
    del made.recipes["body"]
    request, _ = build._request(made, Path("unused"))
    named = {n for pair in request["pairs"] for n in pair} | {p for p in request["parts"]}
    named |= {s["part"] for key in ("points", "skin", "seams") for s in request[key].values()}
    named |= {n for s in request["seams"].values() for n in s["others"]}
    assert "body" not in named and "hood" in named
    assert not any(request[k] for k in ("seen", "lines", "walls", "covers"))


# Real faults of the finished car, all at edges that are cut straight instead of square to a
# leaning skin, with what is measured there. The report calls each a failure. The square cut has
# to empty this list; a value that gets better or worse has to change it too.
KNOWN = {
    **{
        f"{door}-door-{side}: thickness of its sheet, {what}": value
        for side in ("left", "right")
        for door, both in (("front", {"least": 0.87}), ("rear", {"least": 0.88, "largest": 1.12}))
        for what, value in both.items()
    },
    **{
        f"front-door-{side}: gap to its neighbours, {what}": value
        for side in ("left", "right")
        for what, value in (("least", 2.41), ("largest", 3.63))
    },
}


@pytest.mark.cad
def test_whole_car_follows_its_drawings(tmp_path, car):
    """Nobody shaped the generator for this car. What still fails is named in KNOWN."""
    report = vehicle.build_vehicle(Blueprint.model_validate(car), tmp_path / "car", 1700)
    assert [p["name"] for p in report["parts"] if not p["built"]] == []
    checks = {c["check"]: c for c in report["details"]["checks"]}
    failed = {n: c["measured"] for n, c in checks.items() if c["result"] == "fail"}
    assert failed == pytest.approx(KNOWN, abs=0.03)
    lines = {n: c for n, c in checks.items() if "distance to the" in n}
    assert {c["result"] for c in lines.values()} == {"pass"} and len(lines) >= 12
    hood = checks["body: distance to the section-hood outline, largest"]
    assert hood["places_measured"] > 0.6 * hood["places"]
    # What the check could not read is said, and keeps the car from being called good.
    assert all(c["reason"] for c in checks.values() if c["result"] == "not_measured")
    # Every door is read along its whole edge, also where the skin leans more than 45 degrees.
    gaps = [c for n, c in checks.items() if "gap to its" in n]
    assert len(gaps) == 10 and all(c["places_measured"] > 0.9 * c["places"] for c in gaps)
    assert min(c["places"] for c in gaps) > 1800
    assert report["result"] == "fail"
    for check in report["checks"]:
        if check["result"] == "fail":
            assert ", at x " in check["sentence"], check["sentence"]
