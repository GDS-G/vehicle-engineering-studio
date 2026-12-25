"""The active build rules shape the vehicle, and the report claims only what was followed."""

import json
from pathlib import Path
from statistics import median

import pytest

from ves.buildrules.rules import Rule, public_rules
from ves.generators import build, outlines, panels, vehicle
from ves.generators.blueprint import Blueprint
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


def test_two_doors_with_different_gaps_share_the_mean():
    made = planned(HATCHBACK, own(1, 4.0, ["front-door"]))
    front, _ = made.panels["front-door-left"]
    rear, _ = made.panels["rear-door-left"]
    line = [*rear.ring, rear.ring[0]]
    shared = [p for p in front.ring if outlines.nearest(p, line)[0] < 1e-6]
    assert len(shared) > 10
    for p in shared:
        assert panels.gap_at(front, p) == pytest.approx(3.5)
        assert panels.gap_at(rear, p) == pytest.approx(3.5)
    [said] = [
        a for a in made.record()["parts"]["body"]["assumptions"] if "Rules give" in a["reason"]
    ]
    assert said["value"] == 3.5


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
    assert usual_gap("front-door-left", "rear-door-left") == pytest.approx(3.5, abs=0.1)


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
