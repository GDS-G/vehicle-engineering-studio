"""Views from the front and rear: their underside, and one that gives no body. No CAD kernel."""

import copy
import json
from pathlib import Path

import pytest

from ves.contracts import VehicleConcern
from ves.generators import build, outlines, vehicle
from ves.generators.blueprint import Blueprint
from ves.generators.concerns import concerns

FIXTURE = Path(__file__).parents[2] / "fixtures" / "generators" / "invented-traced-sedan.json"
# Half the body from its lower outer corner up to the middle of the roof, (y, z).
SIDE = [(760, 145), (800, 330), (905, 700), (850, 950), (640, 1330), (400, 1420), (0, 1440)]
# What a person or an AI draws before that corner: the underside, from further in.
UNDERSIDES = {
    "flat-50": [(710, 145)],
    "flat-100": [(660, 145)],
    "flat-135": [(625, 145)],
    "flat-200": [(560, 145)],
    "flat-600": [(160, 145)],
    "flat-from-the-middle": [(0, 145)],
    "rising-30": [(0, 115)],
    "rising-60": [(0, 85)],
    "rising-1-in-8": [(0, 50)],
    "falling-30": [(0, 175)],
    "falling-60": [(0, 205)],
    "traced-by-hand": [(0, 150), (300, 147), (305, 151), (600, 146)],
}


def car(lines: dict[str, list], corners: list[int] | None = None) -> Blueprint:
    """The invented sedan with a silhouette from each named end."""
    data = json.loads(FIXTURE.read_text("utf-8"))
    like = {k: v for k, v in data["outlines"]["cabin"].items() if k not in ("x", "points")}
    for view, points in lines.items():
        data["drawings"][f"{view}-view"] = data["drawings"]["front-view"] | {"view": view}
        line = {"use": "silhouette", "view": view, "drawing": f"{view}-view", "corners": corners}
        data["outlines"][f"{view}-outline"] = like | line | {"points": [list(p) for p in points]}
    return Blueprint.model_validate(data)


def widths(made: build.Plan) -> list[float]:
    traced = made.body.traced
    return [
        traced.width(x, z)
        for x in range(int(traced.tail) + 200, int(traced.nose) - 200, 300)
        for z in range(160, 1300, 60)
        if z < traced.top(x) - 30
    ]


@pytest.fixture(scope="module")
def without():
    """The bodies of the same lines drawn from the corner up, which have always been built."""
    found = {}

    def body(view: str, corners: list[int] | None) -> list[float]:
        key = view, None if corners is None else len(corners)
        if key not in found:
            found[key] = widths(build.plan(car({view: SIDE}, corners)))
        return found[key]

    return body


@pytest.mark.parametrize("view", ["front", "rear"])
@pytest.mark.parametrize("name", UNDERSIDES)
def test_the_underside_of_a_view_from_an_end_is_no_side(name, view, without):
    """Read as side, 760 mm of flat underside gave a body with a point at the bottom, or none."""
    made = build.plan(car({view: [*UNDERSIDES[name], *SIDE]}))
    assert "body" in made.recipes and made.unused == {} and "body" not in made.failed
    assert max(abs(a - b) for a, b in zip(widths(made), without(view, None), strict=True)) < 0.5
    [said] = [a for a in made.inputs["body"].assumptions if a.name.endswith("underside_not_used")]
    assert said.name == f"{view}-outline_underside_not_used"
    assert said.value == pytest.approx(760, abs=3) and "145 mm above the ground" in said.reason
    assert f"Seen from the {view}" in said.reason


@pytest.mark.parametrize("view", ["front", "rear"])
@pytest.mark.parametrize("name", ["flat-from-the-middle", "rising-60"])
def test_a_marked_corner_ends_the_underside_just_the_same(name, view, without):
    before = UNDERSIDES[name]
    made = build.plan(car({view: [*before, *SIDE]}, [len(before)]))
    assert "body" in made.recipes
    assert max(abs(a - b) for a, b in zip(widths(made), without(view, []), strict=True)) < 0.01


def test_a_line_from_the_sill_up_is_read_as_before(without):
    made = build.plan(car({"rear": SIDE}))
    assert not [a for a in made.inputs["body"].assumptions if "underside" in a.name]
    assert outlines.underside(made.placed.outlines["rear-outline"]) is None
    for line in made.placed.traced("section").values():
        assert outlines.underside(line) is None


@pytest.mark.parametrize("marked", [True, False])
def test_a_section_that_begins_with_the_underside_is_read_from_its_corner(marked):
    data = json.loads(FIXTURE.read_text("utf-8"))
    plain = widths(build.plan(Blueprint.model_validate(data)))
    cabin = data["outlines"]["cabin"]
    y, z = cabin["points"][0]
    cabin["points"] = [[0.0, z - 20.0], [y - 300.0, z - 8.0], *cabin["points"]]
    cabin["corners"] = [2, *(c + 2 for c in cabin["corners"] or [] if c)] if marked else None
    made = build.plan(Blueprint.model_validate(data))
    assert "body" in made.recipes
    assert max(abs(a - b) for a, b in zip(widths(made), plain, strict=True)) < (0.01, 0.5)[marked]
    [said] = [a for a in made.inputs["body"].assumptions if a.name.endswith("underside_not_used")]
    assert said.name == "cabin_underside_not_used" and said.value == pytest.approx(y, abs=3)
    assert "Seen from the front" in said.reason


def test_the_side_begins_at_the_lower_outer_corner():
    assert outlines.side_from(SIDE) == 0
    assert outlines.side_from([(0, 145), *SIDE]) == 1
    assert outlines.side_from([(0, 85), (400, 120), *SIDE]) == 2
    # A little step in a hand-traced underside does not end it.
    assert outlines.side_from([*UNDERSIDES["traced-by-hand"], *SIDE]) == 4
    # A hull that leans out steeper than 1 in 4 from the middle is a side, not an underside.
    hull = [(300, 145), (900, 400), (905, 700), (640, 1330), (0, 1440)]
    assert outlines.side_from(hull) == 0
    # And nothing above the widest place is taken for the underside.
    assert outlines.side_from([(900, 145), (905, 700), (0, 705)]) == 0


def test_of_two_places_at_one_height_the_outer_one_is_the_side():
    """50 mm of underside before the corner made the sill of the body 50 mm narrower."""
    shown = outlines.wall([(710.0, 145.0), *[(float(y), float(z)) for y, z in SIDE]], 0.0)
    assert shown.half(145.0) == pytest.approx(760) and shown.half(330.0) == pytest.approx(800)


def waisted(y: float) -> list:
    """A view from an end that is only that wide at half the height of the doors."""
    return [*SIDE[:2], (y, 500), *SIDE[2:]]


@pytest.mark.parametrize("view", ["front", "rear"])
def test_a_view_that_gives_no_body_is_left_out_and_named(view, without):
    blueprint = car({view: waisted(300)})
    made = build.plan(blueprint)
    name = f"{view}-outline"
    assert "body" in made.recipes and "body" not in made.failed
    # The body is that of the other drawings, and nothing is compared with the view any more.
    alone = build.plan(Blueprint.model_validate(json.loads(FIXTURE.read_text("utf-8"))))
    assert widths(made) == widths(alone)
    assert made.placed.traced("silhouette", view) == {} and name in made.blueprint.outlines
    seen, (z, drawn, others) = made.unused[name]
    assert seen == view and z == pytest.approx(500, abs=15)
    assert drawn == pytest.approx(300, abs=10) and others > 850
    [left] = [text for key, (text,) in made.left_out().items() if key == f"view: {name}"]
    assert f"The outline {name}, drawn from the {view}, is not used" in left
    assert f"{z:.0f} mm above the ground" in left and f"half width of {drawn:.0f} mm" in left
    assert left.endswith("The body is built from the other drawings")
    found = vehicle.quick_check(blueprint, plan=True)
    assert found.buildable
    [item] = [i for i in found.left_out if i.code == "view_left_out"]
    assert item.sentence == left and item.part == "body" and item in found.missing
    [concern] = [c for c in concerns(made, []) if c["code"] == "view_left_out"]
    VehicleConcern.model_validate(concern)
    assert (concern["kind"], concern["severity"]) == ("unclear", "high")
    assert (concern["view"], concern["outline"], concern["part"]) == (view, name, "body")
    assert concern["box_mm"][2] < z < concern["box_mm"][5]
    assert concern["unclear"] + " " + concern["assumed"] == left


def test_only_the_view_that_gives_no_body_is_left_out(without):
    """The front view stands above the rear one. Without it the rear view gives the widths."""
    made = build.plan(car({"front": waisted(300), "rear": SIDE}))
    assert list(made.unused) == ["front-outline"] and "body" in made.recipes
    assert list(made.placed.traced("silhouette", "rear")) == ["rear-outline"]
    assert widths(made) == pytest.approx(without("rear", None), abs=0.01)
    both = build.plan(car({"front": waisted(300), "rear": waisted(300)}))
    assert list(both.unused) == ["front-outline", "rear-outline"] and "body" in both.recipes
    assert both.unused["rear-outline"] == ("rear", pytest.approx(both.unused["front-outline"][1]))


def test_a_waist_that_can_be_built_is_built():
    """The view from the front counts above the top view, so a waist that it shows is no error."""
    made = build.plan(car({"front": waisted(700)}))
    assert made.unused == {} and "body" in made.recipes
    traced = made.body.traced
    assert max(traced.width(x, 500.0) for x in traced.xs) < 760
    assert copy.copy(made.left_out()).keys().isdisjoint({"view: front-outline"})
