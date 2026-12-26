"""The active build rules shape the vehicle, and the report claims only what was followed."""

import json
from pathlib import Path
from statistics import median

import pytest

from ves.buildrules.rules import Rule, public_rules
from ves.contracts import VehicleConcern
from ves.generators import build, concerns, fair, outlines, panels, square, vehicle
from ves.generators.blueprint import Blueprint
from ves.generators.body_shape import Gap
from ves.generators.inputs import GeneratorError
from ves.generators.ruled import Rules

FIXTURES = Path(__file__).parents[2] / "fixtures/generators"
HATCHBACK = json.loads((FIXTURES / "invented-traced-hatchback.json").read_text("utf-8"))


@pytest.fixture
def doors(car_with_doors):
    for name, kind in (("front-door", "front_door"), ("rear-door", "rear_door")):
        car_with_doors["outlines"][name] |= {"use": "panel", "panel": kind}
    return car_with_doors


def own(number, gap, parts=(), **more):
    """A confirmed rule of a data folder that counts instead of S1."""
    return Rule(
        rule_id=f"L{number}",
        decided_by="owner",
        text=f"Seams are {gap} mm",
        parts=list(parts),
        check={"kind": "seam_width", "gap_mm": gap, "tolerance_mm": 0.4},
        limits_basis="decided",
        replaces={"rule_id": "S1", "version": 1},
        **more,
    )


def planned(data, *rules):
    return build.plan(Blueprint.model_validate(data), rules=[*public_rules(), *rules])


def width(made, part, p):
    seam, _ = made.panels[part]
    return panels.gap_at(seam, p)


def test_confirmed_gap_shapes_the_next_vehicle(doors):
    usual, made = planned(doors), planned(doors, own(1, 4.0, ["front-door"]))
    assert usual.recipes["front-door-left"] != made.recipes["front-door-left"]
    assert usual.recipes["body"] != made.recipes["body"]
    front, _ = made.panels["front-door-left"]
    rear, _ = made.panels["rear-door-left"]
    first = max(front.ring, key=lambda p: p[0])
    assert width(made, "front-door-left", first) == 4.0
    assert width(made, "rear-door-left", min(rear.ring, key=lambda p: p[0])) == 3.0
    record = made.record()
    used = {r["rule_id"]: r for r in record["rules_used"]}
    assert used["L1"] | {"version": 1} == {
        "rule_id": "L1",
        "version": 1,
        "field": "gap_mm",
        "value": 4.0,
        "unit": "mm",
        "roles": ["front-door"],
    }
    assert "rear-door" in used["S1"]["roles"] and "front-door" not in used["S1"]["roles"]
    # The value is no assumption any more, and the check measures against the rule.
    assumed = {a["name"] for a in record["parts"]["front-door-left"]["assumptions"]}
    assert "panel_gap" not in assumed
    worst = {"value": 3.7, "at_mm": [0, 0, 0]}
    line = {"least": worst, "largest": worst, "places": 1, "places_measured": 1, "lost": []}
    checks = build._whole_gap("front-door-left", line, front.gap)
    assert {(c["result"], c["expected"], c["tolerance"]) for c in checks} == {("pass", 4.0, 0.4)}


def _shared(made):
    front, _ = made.panels["front-door-left"]
    rear, _ = made.panels["rear-door-left"]
    line = [*rear.ring, rear.ring[0]]
    shared = [p for p in front.ring if outlines.nearest(p, line)[0] < 1e-6]
    assert len(shared) > 10
    return front, rear, shared


@pytest.mark.parametrize(
    "rules, width, words",
    [
        ([own(1, 5.0, ["front-door"])], 5.0, "5 mm by rule L1"),  # Not the mean with S1.
        ([own(1, 5.0, ["rear-door"])], 5.0, "5 mm by rule L1"),
        (
            [own(1, 5.0, ["front-door"]), own(2, 3.6, ["rear-door"])],
            4.3,
            "4.3 mm, the mean of L1 (5 mm) and L2 (3.6 mm)",
        ),
        (
            [own(1, 5.0, ["front-door"]), own(2, 3.6, ["rear-door"], vehicle=HATCHBACK["slug"])],
            3.6,
            "3.6 mm by rule L2",
        ),
    ],
)
def test_rank_decides_the_one_gap_between_two_doors(rules, width, words):
    made = planned(HATCHBACK, *rules)
    front, rear, shared = _shared(made)
    for seam in (front, rear):
        assert {round(panels.gap_at(seam, p), 6) for p in shared} == {width}
        assert all(a == b for a, b in (panels.steps_back(seam, p) for p in shared))
        [near] = seam.beside
        assert near.gap.words == words
    said = [
        a
        for a in made.record()["parts"]["body"]["assumptions"]
        if "of the same rank" in a["reason"]
    ]
    assert len(said) == ("mean" in words)


def test_each_gap_keeps_its_width_up_to_the_end_of_the_line_and_the_edges_stay_smooth():
    made = planned(HATCHBACK, own(1, 5.0, ["front-door"]))
    usual = planned(HATCHBACK)
    front, rear, _ = _shared(made)
    assert [runs_on for _, runs_on in front.beside[0].ends] == ["body", "body"]
    ends = [at for at, _ in front.beside[0].ends]
    low = min(ends, key=lambda p: p[1])

    def height(which, seam, way, x):
        ring = panels.edge(which.body, seam, way)
        return min(
            a[1] + (x - a[0]) / (b[0] - a[0]) * (b[1] - a[1])
            for a, b in zip(ring, [*ring[1:], ring[0]], strict=True)
            if min(a[0], b[0]) <= x <= max(a[0], b[0]) and a[0] != b[0]
        )

    # Along the straight sill, from the rear door to the front door.
    moved = {}
    for x in range(-200, 201, 5):
        if abs(x - low[0]) < 6:
            continue
        seam, name = (front, "front-door-left") if x > low[0] else (rear, "rear-door-left")
        door, body = (height(made, seam, way, x) for way in (1, -1))
        before, _ = usual.panels[name]
        plain = height(usual, before, 1, x) - height(usual, before, -1, x)
        assert door - body == pytest.approx(plain * seam.gap.width / 3, abs=0.02)
        moved[x] = body - height(usual, before, -1, x)
    values = [moved[x] for x in sorted(moved)]
    # The edge of the body goes from half of 3 to half of 5 mm, always the same way.
    assert values[0] == pytest.approx(0, abs=0.01) and values[-1] == pytest.approx(-1, abs=0.05)
    assert all(b < a + 0.005 for a, b in zip(values, values[1:], strict=False))
    for seam in (front, rear):
        ring = panels.edge(made.body, seam, -1)
        turns = fair.turns(ring)
        beside = [
            abs(turns[i])
            for i, p in enumerate(ring)
            if 6 < abs(p[0] - low[0]) < 200 and p[1] < low[1] + 5
        ]
        assert len(beside) > 8 and max(beside) < 0.25


def test_an_edge_that_runs_on_past_the_neighbour_moves_slowly():
    """A long panel over two others: the panel has no corner where their line ends."""
    three, five, four = Gap(3.0), Gap(5.0), Gap(4.0)
    ring = [(0.0, 0.0), (800.0, 0.0), (800.0, 300.0), (400.0, 300.0), (0.0, 300.0)]
    long = panels.Seam("long", None, "side", ring, (1, -1), gap=three)
    small = [(400.0, 300.0), (800.0, 300.0), (800.0, 600.0), (400.0, 600.0)]
    other = panels.Seam("small", None, "side", small, (1, -1), gap=five)
    long.beside = panels.beside(long, other, four)
    other.beside = panels.beside(other, long, four)
    at = {runs_on for near in long.beside for p, runs_on in near.ends if p == (400.0, 300.0)}
    assert at == {"panel"}
    places = [panels.steps_back(long, (x, 300.0)) for x in (500.0, 400.0, 399.0, 340.0, 200.0)]
    own_side = [a for a, _ in places]
    assert own_side == pytest.approx([2.0, 2.0, 2.0, 1.75, 1.5], abs=0.001)
    assert [a + b for a, b in places] == pytest.approx([4, 4, 3, 3, 3])
    assert panels.beside(long, other, three) and not panels.beside(long, long, three)


def test_every_place_is_checked_against_the_gap_that_counts_there():
    made = planned(HATCHBACK, own(1, 5.0, ["front-door"]))
    _, rear, shared = _shared(made)
    x, z = shared[len(shared) // 2]
    back = min(rear.ring, key=lambda p: p[0])
    line = {
        "least": {"value": 3.0, "at_mm": [back[0], 700.0, back[1]]},
        "largest": {"value": 5.0, "at_mm": [x, 700.0, z]},
        "places": 2,
        "places_measured": 2,
        "lost": [],
    }
    checks = build._whole_gap("rear-door-left", line, rear.gap, rear)
    assert [c["result"] for c in checks] == ["pass", "pass"]
    # 4 mm lies between both and is right nowhere.
    line["each"] = [[x, 700.0, z, 4.0], [back[0], 700.0, back[1], 4.0]]
    least, largest = build._whole_gap("rear-door-left", line, rear.gap, rear)
    assert (least["result"], least["measured"], least["expected"]) == ("fail", 4.0, 5.0)
    assert least["reason"] == "What counts here is 5 mm by rule L1"
    assert (largest["result"], largest["measured"], largest["expected"]) == ("fail", 4.0, 3.0)
    assert "reason" not in largest
    [concern] = concerns._gaps(made, [least])
    VehicleConcern.model_validate(concern)
    assert "4.0 mm there instead of 5.0 mm. What counts here is 5 mm" in concern["unclear"]


def test_what_is_not_followed_is_named_with_its_reason(doors):
    made = planned(doors, own(1, 40.0), own(2, 4.0, vehicle="another-car"))
    record = made.record()
    assert [r["rule_id"] for r in record["rules_used"]] == []
    left = {r["rule_id"]: r["reason"] for r in record["rules_not_followed"]}
    assert "40 mm cannot be built" in left["L1"] and "3 mm was used" in left["L1"]
    assert "L2" not in left  # It is for another vehicle.
    assert "no number" in left["S4"] and "no creases" in left["S3"]
    named = {r["rule_id"] for r in record["rules_used"]} | set(left)
    active = {r.rule_id for r in public_rules() if r.state == "active"}
    assert active - {"S1"} <= named
    assert made.panels["front-door-left"][0].gap.width == 3.0


def test_seam_rule_beside_s1_says_that_s1_counted(doors):
    beside = own(1, 4.0).model_copy(update={"replaces": None})
    made = planned(doors, beside)
    left = {r["rule_id"]: r["reason"] for r in made.record()["rules_not_followed"]}
    assert "does not replace S1" in left["L1"]
    assert made.panels["front-door-left"][0].gap.width == 3.0


def test_outranked_rule_names_the_one_that_counts(doors):
    made = planned(doors, own(1, 4.0), own(2, 5.0, ["front-door"]))
    left = {r["rule_id"]: r["reason"] for r in made.record()["rules_not_followed"]}
    assert left["S1"] == "Another rule counts instead: L1 for rear-door; L2 for front-door"
    all_doors = [own(1, 4.0, ["front-door"]), own(2, 5.0, ["front-door", "rear-door"])]
    with pytest.raises(GeneratorError):  # Two of one rank for the front doors.
        planned(doors, *all_doors)
    vehicle_id = "7b0c3f2e-52f5-4f0e-9d0c-0d6a5a3f1c11"
    ours = own(2, 5.0, vehicle=vehicle_id)
    made = planned(doors | {"vehicle_id": vehicle_id}, own(1, 4.0, ["front-door"]), ours)
    left = {r["rule_id"]: r["reason"] for r in made.record()["rules_not_followed"]}
    assert left["L1"] == "Another rule counts instead: L2 for front-door"


def test_rule_of_a_part_that_was_not_built_is_not_claimed(doors):
    made = planned(doors, own(1, 4.0, ["front-door"]))
    made.rules.built({"rear-door"})  # The front doors came out broken.
    assert [r["rule_id"] for r in made.rules.used()] == ["S1"]
    left = {r["rule_id"]: r["reason"] for r in made.rules.not_followed()}
    assert "no part with this gap was built" in left["L1"]


def test_proposed_rule_changes_nothing(doors):
    made = planned(doors, own(1, 4.0, state="proposed"))
    assert {r["rule_id"] for r in made.record()["rules_used"]} == {"S1"}


def test_rule_without_a_part_that_needs_it_is_not_claimed(car_with_doors):
    record = planned(car_with_doors).record()
    assert record["rules_used"] == []
    left = {r["rule_id"]: r["reason"] for r in record["rules_not_followed"]}
    assert left["S1"] == "No part of this vehicle needs it"


def test_rules_that_contradict_each_other_end_the_build(doors, tmp_path):
    rules = [*public_rules(), own(1, 4.0), own(2, 5.0)]
    blueprint = Blueprint.model_validate(doors)
    with pytest.raises(GeneratorError, match="L1 and L2") as caught:
        vehicle.build_vehicle(blueprint, tmp_path / "car", rules=rules)
    assert caught.value.code == "rules_contradict"
    found = vehicle.quick_check(blueprint, rules=rules)
    assert not found.buildable and any("L1 and L2" in i.sentence for i in found.missing)


def test_without_rules_nothing_changes(doors):
    blueprint = Blueprint.model_validate(doors)
    bare, ruled = build.plan(blueprint), build.plan(blueprint, rules=public_rules())
    assert bare.recipes.keys() == ruled.recipes.keys()
    assert all(bare.recipes[n]["steps"] == ruled.recipes[n]["steps"] for n in bare.recipes)
    assert bare.record()["rules_used"] == bare.record()["rules_not_followed"] == []


@pytest.mark.parametrize("gap", [1.5, 8.0])
def test_widest_and_narrowest_gap_can_be_planned(gap, doors):
    made = planned(doors, own(1, gap))
    assert {"front-door-left", "rear-door-left"} <= made.recipes.keys()
    assert not made.body.unusable


def test_rules_object_without_s1_gives_the_usual_gap():
    assert Rules([own(1, 4.0)]).gap("hood").width == 3.0


@pytest.mark.cad
def test_confirmed_rule_shapes_the_whole_car(tmp_path):
    rules = [*public_rules(), own(1, 4.0, ["front-door"])]
    blueprint = Blueprint.model_validate(HATCHBACK)
    report = vehicle.build_vehicle(blueprint, tmp_path / "car", 1700, rules=rules)
    assert all(p["built"] for p in report["parts"])
    short = vehicle.summary(report)
    assert {r["rule_id"]: r["value"] for r in short["rules_used"]} == {"L1": 4.0, "S1": 3.0}
    assert "S4" in {r["rule_id"] for r in short["rules_not_followed"]}
    seams = report["details"]["measured"]["seams"]

    def usual_gap(part, beside):
        found = [s for n, s in seams.items() if n.startswith(f"{part}@") and s["to"] == beside]
        return median(s["gap_mm"] for s in found)

    # The median, because the gap is still uneven where the skin leans.
    assert usual_gap("front-door-left", "body") == pytest.approx(4.0, abs=0.1)
    assert usual_gap("rear-door-left", "body") == pytest.approx(3.0, abs=0.1)
    assert usual_gap("front-door-left", "rear-door-left") == pytest.approx(4.0, abs=0.1)


@pytest.mark.cad
def test_built_door_gets_smaller_by_the_wider_gap(doors, tmp_path):
    from build123d import import_brep

    from ves.cad.worker import load_recipe, run_recipe

    sizes = []
    for name, rules in (("usual", []), ("wide", [own(1, 5.0)])):
        recipe = load_recipe(planned(doors, *rules).recipes["front-door-left"])
        run_recipe(recipe, tmp_path / name, timeout_s=600)
        sizes.append(import_brep(str(tmp_path / name / "part.brep")).bounding_box().size)
    # One millimetre more on each side, along the skin, which leans in at the top.
    assert sizes[0].X - sizes[1].X == pytest.approx(2.0, abs=0.2)
    assert 1.2 < sizes[0].Z - sizes[1].Z < 2.1


def test_the_skin_is_looked_at_wherever_an_edge_needs_it(monkeypatch):
    """Elsewhere the planned skin counts, and there a gap came out 2 mm wrong."""
    made, asked, found = planned(HATCHBACK, own(1, 5.0, ["front-door"])), set(), panels._skin

    def skin(body, view, p):
        asked.add(panels._name(view, p))
        return found(body, view, p)

    for name in ("front-door-left", "rear-door-left", "hood"):
        seam, side = made.panels[name]
        known = panels.looked_at(made.body, seam)
        asked.clear()
        with monkeypatch.context() as patched:
            patched.setattr(panels, "_skin", skin)
            for way in (1, -1):
                panels.edge(made.body, seam, way)
        assert asked and asked <= set(known), name
        wall = {panels._name(seam.view, p) for p in square.Ways(made.body, seam, side).ring}
        assert wall <= set(known), name
