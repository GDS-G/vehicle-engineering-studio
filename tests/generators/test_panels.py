"""Doors, hood and trunk lid as parts of their own, from one line shared with the body."""

import copy
import importlib.util
import itertools
import math
import random

import pytest

from ves.buildrules.subject import Subject
from ves.cad.recipe import Recipe
from ves.contracts import VehicleConcern
from ves.generators import build, fair, outlines, panels, vehicle
from ves.generators.blueprint import Blueprint
from ves.generators.body_shape import PANEL_GAP_MM, Gap
from ves.generators.concerns import concerns

KINDS = {
    "front-door": "front_door",
    "rear-door": "rear_door",
    "engine-bay": "hood",
    "trunk-bay": "trunk",
}


# A real fault: where the skin leans, a door cut straight across comes too close to the body. The
# square cut has to empty this list; a value that gets better or worse has to change it too.
LEANING = {
    f"front-door-{side}: thickness of its sheet, {what}": value
    for side in ("left", "right")
    for what, value in (("least", 0.89), ("largest", 1.12))
}


def failed(checks):
    """What is wrong. Places that could not be read are named, and are neither right nor wrong."""
    unread = [c for c in checks if c["result"] == "not_measured"]
    assert all("gap to its" in c["check"] and " places " in c["reason"] for c in unread)
    return {c["check"]: c["measured"] for c in checks if c["result"] == "fail"}


def with_panels(data, *names):
    data = copy.deepcopy(data)
    for name in names or KINDS:
        data["outlines"][name] |= {"use": "panel", "panel": KINDS[name]}
    return data


def planned(data):
    return build.plan(Blueprint.model_validate(data))


def test_closed_panel_lines_become_parts(car_with_trunk_open):
    made = planned(with_panels(car_with_trunk_open))
    assert list(made.recipes) == [
        "frame",
        "body",
        "engine-bay",
        "front-door-left",
        "front-door-right",
        "rear-door-left",
        "rear-door-right",
        "trunk-bay",
    ]
    for recipe in made.recipes.values():
        Recipe.model_validate(recipe)
    record = made.record()
    assert record["panels"]["front-door-right"]["title"] == "Front door, right"
    assert record["panels"]["engine-bay"]["title"] == "Hood"
    sheets = [a for a in record["parts"]["engine-bay"]["assumptions"]]
    assert {"panel_gap", "sheet_thickness"} <= {a["name"] for a in sheets}


def test_body_and_panel_end_half_a_gap_beside_the_line(car_with_doors):
    made = planned(with_panels(car_with_doors, "front-door", "rear-door"))
    shape = made.body
    for seam in shape.seams:
        opening = next(c for c in shape.cuts if c.name == f"opening-{seam.name}")
        panel = panels.set_back(shape, seam.view, seam.ring, PANEL_GAP_MM / 2)
        for ring, side in ((opening.ring, 1), (panel, -1)):
            for p in ring:
                away = outlines.clearance(p, seam.ring)
                # Seen from the side, a gap in a leaning roof looks narrower than it is.
                assert 0.2 < side * away < PANEL_GAP_MM
        # Where the skin stands nearly upright it looks hardly narrower.
        low = [p for p in panel if p[1] < 700]
        assert 1.42 < max(-outlines.clearance(p, seam.ring) for p in low) < 1.501


def shared_line(data):
    """Two doors that end at the same upright line, so that no skin is left between them."""
    data = copy.deepcopy(with_panels(data, "front-door", "rear-door"))
    front, rear = (data["outlines"][n] for n in ("front-door", "rear-door"))
    front["points"] = [p for p in front["points"] if p[0] > -1300] + [[-1430, 1310], [-1430, 230]]
    rear["points"] = [[-1430, 230], [-1430, 1290]] + [p for p in rear["points"] if p[0] < -1500]
    return data


def test_step_and_flange_round_a_door(car_with_doors):
    made = planned(with_panels(car_with_doors, "front-door", "rear-door"))
    steps = {s["id"]: s for s in made.recipes["body"]["steps"]}
    ways = {}
    for seam in made.body.seams:
        hole = panels.through(made.body, seam)
        assert all(-outlines.clearance(p, seam.ring) > 10 for p in hole)
        # Seen from the side, a flange on a leaning skin looks narrower than it is.
        low = [-outlines.clearance(p, seam.ring) for p in outlines._dense(hole) if 300 < p[1] < 600]
        assert sorted(low)[len(low) // 2] == pytest.approx(panels.FLANGE_MM, abs=3)
        for side, sign in (("left", 1), ("right", -1)):
            way = steps[f"step-{seam.name}-{side}-floor"]["transform"]["translation_mm"]
            assert math.hypot(*way) == pytest.approx(panels.STEP_MM)
            assert way[1] * sign < 0  # Into the vehicle.
            ways.setdefault(side, []).append(way)
    assert all(a == b for a, b in ways.values())  # Both steps of a pillar are level.


def test_hole_ends_lower_where_the_door_reaches_into_the_roof(car_with_doors):
    made = planned(with_panels(car_with_doors, "front-door"))
    [seam] = made.body.seams
    hole = panels.through(made.body, seam)
    top = max(z for _, z in seam.ring)
    x = next(p[0] for p in seam.ring if p[1] > top - 1)
    lean = panels.normal(made.body, seam, (x, top - 5), 1)[2]
    assert lean > 0.4
    # The wall is 30 mm thick and leans, so its inner side lies lower than its outer side.
    assert top - max(z for _, z in hole) > 0.9 * panels.WALL * lean


def test_doors_on_one_line_keep_a_pillar(car_with_doors):
    made = planned(shared_line(car_with_doors))
    front, rear = (panels.through(made.body, s) for s in made.body.seams)
    left = min(x for x, _ in front) - max(x for x, _ in rear)
    assert 1.8 * panels.FLANGE_MM < left <= 2 * panels.FLANGE_MM + 0.1
    for seam in made.body.seams:
        # The flange is looked at on the shared line too, where the other door has no hole.
        middle = [at for at, _ in panels.flange_places(made.body, seam).values()]
        assert sum(abs(x + 35) < 20 for x, _, _ in middle) > 10


def test_flange_that_is_missing_or_was_not_cut_free_is_found(car_with_doors):
    made = planned(with_panels(car_with_doors, "front-door"))
    places = panels.flange_places(made.body, made.body.seams[0])
    walls, depths = dict.fromkeys(places, 10.0), dict.fromkeys(places, panels.STEP_MM)

    def results(name, wall, depth):
        checks = build._flange_checks(made, walls | {name: wall}, depths | {name: depth})
        return [c["result"] for c in checks]

    for name in list(places)[::12]:
        # The wall below a windshield is thicker, and the step in front of it is still cut.
        assert results(name, 47.0, 20.0) == ["pass", "pass"]
        assert results(name, 8.0, 16.9) == ["pass", "pass"]  # A roughly drawn door.
        assert results(name, 30.0, 0.0) == ["pass", "fail"]  # Not cut.
        assert results(name, 2.0, 20.0) == ["fail", "pass"]
        assert results(name, 30.0, 400.0) == ["pass", "fail"]  # It met something behind a hole.
        assert results(name, None, None) == ["fail", "fail"]


@pytest.mark.parametrize("closed", [False, True])
def test_loops_of_a_tight_corner_are_cut_off(closed):
    square = [(0, 0), (100, 0), (100, 100), (0, 100)]
    loop = [(0, 0), (100, 0), (100, 60), (110, 50), (95, 50), (100, 100), (0, 100)]
    assert panels.unfolded(square) == square
    ring = panels.unfolded(loop[::-1] if closed else loop)
    assert outlines.crossing([*ring, ring[0]], True) is None
    assert abs(panels.area(ring)) == pytest.approx(abs(panels.area(square)), rel=0.03)


@pytest.mark.parametrize(
    "name", ["body", "frame", "front-door-left", "tyre-front-left", "assembly"]
)
def test_panel_never_takes_the_name_of_another_part(name, car_with_trunk_open):
    data = with_panels(car_with_trunk_open)
    before = planned(data)
    data["outlines"][name] = data["outlines"].pop("engine-bay")
    made = planned(data)
    assert len(made.recipes) == len(before.recipes)
    for part in ("frame", "body", "front-door-left"):
        assert made.recipes[part]["steps"][-1]["id"] == before.recipes[part]["steps"][-1]["id"]
        kept, first = (len(m.recipes[part]["steps"]) for m in (made, before))
        assert kept == first
    assert made.panels[f"panel-{name}"][0].kind == "hood"
    [said] = [a for a in made.inputs["body"].assumptions if a.name == f"{name}_part_name"]
    assert said.value == f"panel-{name}"


def doors_apart(data, distance):
    """Two doors with upright edges that were drawn this far apart."""
    data = with_panels(data, "front-door", "rear-door")
    front, rear = (data["outlines"][n] for n in ("front-door", "rear-door"))
    front["points"] = [p for p in front["points"] if p[0] > -1300] + [[-1430, 1310], [-1430, 230]]
    x = -1430 - distance
    rear["points"] = [[x, 230], [x, 1290]] + [p for p in rear["points"] if p[0] < -1500]
    return data


@pytest.mark.parametrize("distance", [0, 2, 4, 8, 11])
def test_doors_drawn_a_little_apart_share_one_line(distance, car_with_doors):
    made = planned(doors_apart(car_with_doors, distance))
    front, rear = made.body.seams
    shared = [p for p in outlines._dense(front.ring) if p[0] < 0 and 260 < p[1] < 1260]
    assert len(shared) > 40
    for p in shared:
        assert abs(outlines.clearance(p, rear.ring)) < 0.25  # Between two points of a curve.
        # In the middle of both, but bent gently to the upper corner of the front door instead of
        # with a jog where the lower door ends.
        assert abs(p[0] + 1430 + distance / 2 - 1395) < (0.05 if distance < 2 else distance / 2)
    # The corner of the lower door stays a corner: neither line cuts it off.
    [corner] = [p for p in rear.ring if 1280 < p[1] < 1300 and p[0] > -60]
    assert corner[0] == pytest.approx(-1430 - distance / 2 + 1395, abs=0.05 + distance / 2)
    assert abs(outlines.clearance(corner, front.ring)) < 0.25
    assert not made.body.narrow
    said = [a for a in made.inputs["body"].assumptions if a.name.endswith("_one_line")]
    assert [a.value for a in said] == ([pytest.approx(distance, abs=0.1)] if distance else [])


def leaning_doors(data, room, turned=False):
    """The rear door follows the leaning edge of the front one; below zero they overlap."""
    points = [[-1360 - room, 1310], [-1390 - room, 230], [-2330, 230], [-2330, 400]]
    points += [[-2240, 600], [-2120, 950], [-2020, 1290]]
    data["outlines"]["rear-door"]["points"] = points[::-1] if turned else points
    return with_panels(data, "front-door", "rear-door")


@pytest.mark.parametrize("room", [-11, -8, -4, -2, 0, 4, 8])
@pytest.mark.parametrize("turned", [False, True])
def test_doors_that_overlap_share_one_line_too(room, turned, car_with_doors):
    made = planned(leaning_doors(car_with_doors, room, turned))
    front, rear = made.body.seams
    for z in range(231, 1309, 7):
        x = 1395 - 1360 - 30 * (1310 - z) / 1080 - room / 2
        for ring in (front.ring, rear.ring):
            assert abs(outlines.clearance((x, z), ring)) < 0.6
    assert not made.body.narrow


def crossings(ring, z):
    """Where a level line meets the edges of a ring."""
    edges = zip(ring, ring[1:] + ring[:1], strict=True)
    return [
        a[0] + (b[0] - a[0]) * (z - a[1]) / (b[1] - a[1])
        for a, b in edges
        if (a[1] - z) * (b[1] - z) < 0
    ]


@pytest.mark.parametrize("room", [-9, -4, 0, 5])
def test_shared_line_keeps_both_panels_apart_and_whole(room):
    front = [(-600, 230), (-610, 860), (-1180, 1310), (-1360, 1310), (-1390, 230)]
    rear = [(-1360 - room, 1310), (-1390 - room, 230), (-2330, 230), (-2020, 1290)]
    wave = [round(1.5 * math.sin(k), 3) for k in range(400)]
    rough = [
        [(x + wave[i], z + wave[i + 7]) for i, (x, z) in enumerate(panels._close_set(ring))]
        for ring in (front, rear)
    ]
    for one, two in ((front, rear), rough, (rough[0][::-1], rough[1])):
        first, second, apart = panels.as_one(one, two, 12)
        assert abs(room) - 3 < apart < abs(room) + 4
        for new, old in ((first, one), (second, two)):
            assert abs(panels.area(new)) == pytest.approx(abs(panels.area(old)), rel=0.02)
        for z in (240.1234 + 15 * k for k in range(70)):
            left, right = max(crossings(second, z)), min(crossings(first, z))
            assert abs(left - right) < 1.5


def can_be_built(made):
    """Every step up to the kernel, without building."""
    for seam in made.body.seams:
        assert panels.looked_at(made.body, seam)
    for recipe in made.recipes.values():
        build.load_recipe(recipe)


@pytest.mark.parametrize("seed", range(24))
def test_no_drawn_door_edge_stops_the_car(seed, car_with_doors):
    chance = random.Random(seed)
    room, count = chance.uniform(-8, 8), chance.randint(1, 5)
    edge = [
        [
            round(-1360 - room - 30 * k / count + chance.uniform(-3, 3)),
            round(1310 - 1080 * k / count + chance.uniform(-3, 3)),
        ]
        for k in range(count + 1)
    ]
    rest = [[-2330, 230], [-2330, 400], [-2240, 600], [-2120, 950], [-2020, 1290]]
    car_with_doors["outlines"]["rear-door"]["points"] = edge + rest
    made = planned(with_panels(car_with_doors, "front-door", "rear-door"))
    can_be_built(made)
    front, rear = (s.ring for s in made.body.seams)
    for z in (251.1234 + 20 * k for k in range(51)):
        assert abs(min(crossings(front, z)) - max(crossings(rear, z))) < 1.5


@pytest.mark.parametrize("step", [6, 40, 300])
def test_roughly_traced_panels_do_not_stop_the_car(step, car_with_trunk_open):
    chance = random.Random(step)
    data = with_panels(car_with_trunk_open)
    for line in data["outlines"].values():
        if line["use"] == "panel":
            rough = []
            for a, b in zip(line["points"], line["points"][1:] + line["points"][:1], strict=True):
                count = max(1, int(math.dist(a, b) / step))
                rough += [
                    [
                        round(u + (v - u) * k / count + chance.uniform(-2, 2), 1)
                        for u, v in zip(a, b, strict=True)
                    ]
                    for k in range(count)
                ]
            line["points"] = rough
    made = planned(data)
    can_be_built(made)
    assert len(made.body.seams) == 4
    # The inner edge of a half hood wavers round the centre plane, and is still one whole hood.
    [hood] = [s for s in made.body.seams if s.kind == "hood"]
    assert hood.sides == (0,)
    assert min(y for _, y in hood.ring) == pytest.approx(-max(y for _, y in hood.ring), abs=6)


def test_panel_with_an_unusable_line_is_left_out_and_listed(car_with_doors):
    data = with_panels(car_with_doors, "front-door", "rear-door")
    speck = [[-700, 700], [-706, 700], [-706, 706], [-700, 706]]
    data["outlines"]["front-door"]["points"] = speck
    made = planned(data)
    can_be_built(made)
    assert [s.name for s in made.body.seams] == ["rear-door"]
    assert "front-door-left" not in made.recipes and "body" in made.recipes
    [listed] = [c for c in concerns(made) if c["code"] == "panel_unusable"]
    VehicleConcern.model_validate(listed)
    assert "front-door" in listed["title"]


@pytest.mark.parametrize("distance", [14, 20, 40])
def test_narrow_strip_between_doors_is_listed(distance, car_with_doors):
    made = planned(doors_apart(car_with_doors, distance))
    listed = [c for c in concerns(made) if c["code"] == "panel_narrow"]
    assert len(listed) == (distance < 23)
    for c in listed:
        VehicleConcern.model_validate(c)
        assert c["value"]["amount"] == pytest.approx(distance - 3, abs=0.2)


def test_widest_place_can_lie_on_a_door(car_with_doors):
    placed = planned(with_panels(car_with_doors, "front-door", "rear-door")).placed
    half, long, high = 905.0, 4780.0, 1440.0
    low = [placed.size("wheelbase") / 2 + 930 - long, -half, 145.0]
    top = [low[0] + long, half, high]
    body = {"minimum_mm": [low[0], -902.9, 145.0], "maximum_mm": [top[0], 902.9, high]}
    door = {"minimum_mm": [-900.0, 700.0, 230.0], "maximum_mm": [-40.0, half, 1300.0]}
    other = {"minimum_mm": [-900.0, -half, 230.0], "maximum_mm": [-40.0, -700.0, 1300.0]}
    parts = {n: p | {"mirror_mm": 0.0} for n, p in {"body": body, "l": door, "r": other}.items()}

    def width(outside):
        checks = build._size_checks(placed, parts, outside=outside)
        return next(c for c in checks if c["check"] == "body: body_width")

    assert width(())["result"] == "fail"
    assert width(("l", "r"))["result"] == "pass"


def test_open_panel_line_stays_a_line(car_with_doors):
    line = car_with_doors["outlines"]["front-door"]
    open_line = line | {"use": "panel", "closed": False, "points": line["points"][:3]}
    before = planned(car_with_doors)
    car_with_doors["outlines"]["edge"] = open_line
    made = planned(car_with_doors)
    assert made.recipes["body"]["steps"] == before.recipes["body"]["steps"]
    assert not made.panels


def test_door_drawn_as_panel_and_as_opening_is_cut_once(car_with_doors):
    data = with_panels(car_with_doors, "front-door")
    line = data["outlines"]["front-door"]
    points = [[x + 4, z] for x, z in line["points"]]
    twin = {k: v for k, v in line.items() if k != "panel"} | {"use": "opening", "points": points}
    data["outlines"]["front-hole"] = twin
    made = planned(data)
    cuts = [c.name for c in made.body.cuts]
    assert "opening-front-door" in cuts and "opening-front-hole" not in cuts
    [same] = [a for a in made.inputs["body"].assumptions if a.name == "opening-front-hole_same_as"]
    assert same.value == pytest.approx(4, abs=0.5)


def test_window_inside_a_door_opens_the_door_and_not_the_body(car_with_doors):
    data = with_panels(car_with_doors, "front-door")
    line = data["outlines"]["front-door"]
    glass = [[-850, 960], [-1040, 1200], [-1330, 1200], [-1330, 960]]
    window = {k: v for k, v in line.items() if k != "panel"} | {"use": "opening", "points": glass}
    data["outlines"]["front-glass"] = window
    made = planned(data)
    assert "opening-front-glass" not in [c.name for c in made.body.cuts]
    steps = {s["id"]: s for s in made.recipes["front-door-left"]["steps"]}
    assert steps["panel"]["tools"] == ["window-front-glass"]


def test_panel_kind_belongs_to_panel_lines_only(car_with_doors):
    car_with_doors["outlines"]["front-door"]["panel"] = "front_door"
    with pytest.raises(ValueError, match="Only a panel line names a panel"):
        Blueprint.model_validate(car_with_doors)


def test_uneven_gap_is_a_concern(car_with_doors):
    made = planned(with_panels(car_with_doors, "front-door"))
    places = build._seam_places(made, {"body": "", "front-door-left": ""})
    found = {n: {"to": "body", "gap_mm": 3.0, "step_mm": 0.1} for n in places}
    checks = build._seam_checks(made, found, {})
    assert {c["result"] for c in checks if c["check"].startswith("front-door-left")} == {"pass"}
    wide = next(iter(found))
    found[wide] = {"to": "body", "gap_mm": 4.2, "step_mm": -1.4}
    checks = build._seam_checks(made, found, {})
    listed = [c for c in concerns(made, checks) if c["code"].startswith("panel_")]
    assert {c["code"] for c in listed} == {"panel_gap", "panel_step"}
    for c in listed:
        VehicleConcern.model_validate(c)
        assert c["part"] == "front-door-left"
        assert all(
            a <= v <= b
            for a, v, b in zip(c["box_mm"], places[wide]["at"], c["box_mm"][3:], strict=False)
        )


def test_gap_that_could_not_be_read_everywhere_is_no_flaw_of_the_design(car_with_doors):
    """The check calls it a limit of the builder, and the concern must not say otherwise."""
    made = planned(with_panels(car_with_doors, "front-door"))
    line = {"places": 2236, "places_measured": 2231}
    line |= {"least": {"value": 2.7, "at_mm": [800.0, 780.0, 1600.0]}}
    line |= {"largest": {"value": 3.1, "at_mm": [820.0, 780.0, 1620.0]}}
    line["lost"] = [{"kind": "no_neighbour", "count": 5, "at_mm": [825.4, 782.8, 1634.6]}]
    checks = build._whole_gap("front-door-left", line, Gap())
    assert {c["result"] for c in checks} == {"not_measured"}
    [found] = [c for c in concerns(made, checks) if c["code"].startswith("panel_")]
    VehicleConcern.model_validate(found)
    assert (found["kind"], found["code"], found["severity"]) == (
        "unclear",
        "panel_gap_unread",
        "low",
    )
    assert found["unclear"] == checks[0]["reason"] and build.BUILDER in found["unclear"]
    assert found["box_mm"][0] < 825.4 < found["box_mm"][3]
    # Without the body the edge has no neighbour. That is neither the builder's limit nor a
    # concern of its own: the missing body is one already.
    alone = build._whole_gap("front-door-left", line, Gap(), None, False)
    assert {c["result"] for c in alone} == {"not_measured"}
    assert alone[0]["reason"].startswith(build.NO_BODY) and build.BUILDER not in alone[0]["reason"]
    assert [c for c in concerns(made, alone) if c["code"].startswith("panel_")] == []
    places = build._seam_places(made, {"body": "", "front-door-left": ""})
    read = {n: {"to": "rear-door-left", "gap_mm": 3.0, "step_mm": 0.0} for n in list(places)[:9]}
    read |= {n: {"to": None, "gap_mm": None, "step_mm": None} for n in list(places)[9:]}
    steps = [c for c in build._seam_checks(made, read, {}, False) if c.get("seam") == "step"]
    assert [c["result"] for c in steps] == ["not_measured"]
    assert steps[0]["reason"].startswith(build.NO_BODY)
    assert [c for c in concerns(made, steps) if c["code"].startswith("panel_")] == []
    # With the body there, edges that could not be compared everywhere are named as such.
    steps = [c for c in build._seam_checks(made, read, {}) if c.get("seam") == "step"]
    [unread] = [c for c in concerns(made, steps) if c["code"].startswith("panel_")]
    assert unread["code"] == "panel_step_unread" and unread["severity"] == "low"
    assert "edges could not be compared" in unread["title"]
    # One that is too wide where it was read stays a flaw.
    line["largest"]["value"] = 4.2
    line["lost"] = []
    listed = concerns(made, build._whole_gap("front-door-left", line, Gap()))
    assert [(c["kind"], c["severity"]) for c in listed if c["code"] == "panel_gap"] == [
        ("design", "high")
    ]


def test_sheet_that_is_too_thick_says_why_and_is_no_flaw_of_the_design(car_with_doors):
    made = planned(with_panels(car_with_doors, "front-door"))
    place = {"value": 1.113, "at": [2243.8, 70.0, 887.5]}
    sheet = {"least": {"value": 0.95, "at": [2000.0, 0.0, 900.0]}, "largest": place}
    sheet |= {"places": 434, "places_measured": 434}
    checks = build._sheet_checks({"front-door-left": {"sheet": sheet}})
    assert [c["result"] for c in checks] == ["pass", "fail"]
    assert "moved one way" in checks[1]["reason"] and "reason" not in checks[0]
    [found] = [c for c in concerns(made, checks) if c["part"] == "front-door-left"]
    VehicleConcern.model_validate(found)
    assert (found["kind"], found["code"], found["severity"]) == ("unclear", "builder_limit", "high")
    assert found["unclear"].startswith(
        "It is 1.113 mm, not 1 mm, with a limit of 0.1 mm. The inner"
    )
    assert build.BUILDER in found["settle"] and build.BUILDER not in found["unclear"]
    assert found["box_mm"][:3] == place["at"]
    said = vehicle._describe(checks[1], made.blueprint, {"front-door-left": "Front door"})
    assert "is 1.11 mm, expected 1 mm, limit 0.1 mm" in said["sentence"]
    assert said["sentence"].endswith(build.BUILDER)


@pytest.mark.parametrize("named", [True, False])
def test_two_lines_for_one_panel_build_one_and_say_so(named, car_with_doors):
    data = with_panels(car_with_doors, "front-door")
    first = data["outlines"]["front-door"]
    middle = [sum(p[i] for p in first["points"]) / len(first["points"]) for i in (0, 1)]
    small = [[m + (v - m) * 0.8 for v, m in zip(p, middle, strict=True)] for p in first["points"]]
    second = first | {"points": small}
    if not named:
        second["panel"] = "other"
    data["outlines"]["a-second"] = second
    made = planned(data)
    assert set(made.panels) == {"front-door-left", "front-door-right"}
    assert "opening-a-second" not in [c.name for c in made.body.cuts]
    [found] = [c for c in concerns(made) if c["code"] == "panel_twice"]
    VehicleConcern.model_validate(found)
    assert "front-door" in found["title"] and "a-second" in found["title"]
    assert not any("a-second" in k for k in made.left_out())


def test_sheet_that_gets_thin_is_listed(car_with_doors, monkeypatch):
    made = planned(with_panels(car_with_doors, "front-door"))
    listed = {c["part"] for c in concerns(made) if c["code"] == "panel_thin"}
    share = panels.thinnest(made.body, *made.panels["front-door-left"])
    assert ("front-door-left" in listed) == (share < 0.6)
    monkeypatch.setattr("ves.generators.concerns.thinnest", lambda *_: 0.3)
    found = [c for c in concerns(made) if c["code"] == "panel_thin"]
    assert {c["part"] for c in found} == {"front-door-left", "front-door-right"}
    for c in found:
        VehicleConcern.model_validate(c)


def with_lid(data):
    """A trunk lid that closes the rear part of the one opening for window and trunk."""
    bay = data["outlines"]["rear-bay"]
    points = [[-3290, 0], [-3295, 300], [-3310, 478], [-3400, 480], [-3560, 440], [-3630, 280]]
    line = {k: v for k, v in bay.items() if k != "depth"}
    data = copy.deepcopy(data)
    data["outlines"]["lid"] = line | {
        "use": "panel",
        "panel": "trunk",
        "points": [*points, [-3650, 0]],
    }
    return data


@pytest.mark.parametrize("lid", [False, True])
def test_bar_below_the_rear_window_is_a_part_that_touches_the_body(lid, open_car):
    made = planned(with_lid(open_car) if lid else open_car)
    Recipe.model_validate(made.recipes["rear-window-bar"])
    [bar] = made.body.added
    foot = made.body.backlight[0][0]
    assert max(x for x, _ in bar.ring) == pytest.approx(foot)
    bay = next(c for c in made.body.cuts if c.name == "opening-rear-bay")
    assert len(bar.touching) >= 6
    for p in bar.touching:
        assert abs(outlines.clearance(p, bay.ring)) < 0.01  # On the edge of the body,
        assert abs(outlines.clearance(p, bar.ring)) < 0.01  # and on its own.
    assumed = {a.name for a in made.inputs["body"].assumptions}
    assert ("rear-window-bar_width" in assumed) == (not lid)
    if lid:
        [seam] = made.body.seams
        # Beside and behind the bar the body ends at the line of the lid, not of the wider opening.
        assert bay.rear == pytest.approx(min(x for x, _ in bar.ring))
        [differ] = [c for c in concerns(made) if c["code"] == "panel_and_opening"]
        VehicleConcern.model_validate(differ)
        assert "lid" in differ["title"] and differ["value"]["amount"] > 100
        # The lid ends 3 mm behind the bar, also between the corners of the bar.
        ring = outlines._dense(bar.ring)
        behind = [p for p in ring if p[0] < foot - 100 and abs(p[1]) < 400]
        assert len(behind) > 20
        for p in behind:
            assert outlines.clearance(p, seam.ring) == pytest.approx(1.5, abs=0.1)


def test_no_bar_where_the_body_keeps_its_own(car_with_trunk_open):
    assert not planned(car_with_trunk_open).body.added


@pytest.mark.parametrize("pair", [(2.0, 0.0), (0.0, 5000.0)])
def test_parts_that_should_touch_are_a_concern_when_they_do_not(pair, open_car):
    made = planned(open_car)
    gap, overlap = pair
    check = {"check": "touch: body/rear-window-bar", "result": "fail"}
    check |= {"gap_mm": gap, "overlap_mm3": overlap}
    [found] = [c for c in concerns(made, [check]) if c["id"] == "touch-rear-window-bar"]
    VehicleConcern.model_validate(found)
    assert found["code"] == ("parts_apart" if gap else "parts_overlap")
    assert not [c for c in concerns(made, [check | {"result": "pass"}]) if "touch" in c["id"]]


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_car_with_doors_hood_and_trunk_lid_is_built(car_with_trunk_open, tmp_path):
    blueprint = Blueprint.model_validate(with_panels(car_with_trunk_open))
    report = vehicle.build_vehicle(blueprint, tmp_path / "out", 1700, lambda *_: None)
    assert failed(report["details"]["checks"]) == pytest.approx(LEANING, abs=0.03)
    assert report["result"] == "fail" and len(report["parts"]) == 8
    names = {p["name"] for p in report["parts"]}
    assert {f"{n}.step" for n in names} <= {p.name for p in (tmp_path / "out").iterdir()}
    gaps = [c for c in report["checks"] if "gap to its neighbours" in c["sentence"]]
    # Least and largest for each of the six panels, along its whole edge with the corners.
    assert len(gaps) == 12 and not any("could be measured" in c["sentence"] for c in gaps)
    subject = Subject.model_validate_json((tmp_path / "out/subject.json").read_text("utf-8"))
    seams = {p.name: p for p in subject.places if p.kind == "seam"}
    assert len(seams) == 6 and seams["seam-front-door-left"].skin.expected_count >= 1
    assert seams["seam-front-door-left"].parts[:2] == ["front-door-left", "body"]
    assert {p.kind for p in subject.places} == {"seam", "opening", "edge", "pillar", "arch"}


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_doors_on_one_line_are_built_with_a_pillar(car_with_doors, tmp_path):
    made = build.build(
        Blueprint.model_validate(shared_line(car_with_doors)), tmp_path / "out", 1700
    )
    assert {k: v["result"] for k, v in made["build"].items() if v["result"] != "pass"} == {}
    flanges = {c["check"]: c for c in made["checks"] if "flange" in c["check"]}
    assert len(flanges) == 4
    for name, check in flanges.items():
        assert check["result"] == "pass" and check["places"] > 40
        if "depth" in name:
            assert check["measured"] == pytest.approx(20, abs=4)
        else:
            assert check["measured"] > 7
    assert failed(made["checks"]) == pytest.approx(LEANING, abs=0.03)


def test_tools_from_above_end_at_different_heights(car_with_trunk_open):
    """Tops that differ by a rounding error leave a wall that the kernel hangs on."""
    made = planned(with_panels(car_with_trunk_open, "engine-bay", "trunk-bay"))
    tops = [
        s["placement"]["translation_mm"][2] + s["distance"]
        for s in made.recipes["body"]["steps"]
        if s["id"].startswith("opening-") and s["placement"]["rotation_xyzw"][3] == 1
    ]
    assert len(tops) > 1
    assert min(b - a for a, b in itertools.pairwise(sorted(tops))) > 5


def edge(profile):
    """The edge that the kernel cuts along a profile, as points close together."""
    if profile["kind"] == "polygon":
        return outlines._dense([tuple(p) for p in profile["points"]])
    at, found = profile["start"], []
    for piece in profile["segments"]:
        points = [at, *piece.get("through", []), piece["to"]]
        found += [p for part in fair.curve(points) for p in part]
        at = piece["to"]
    return found


def test_cut_edge_stays_beside_the_drawn_line_on_every_panel(car_with_trunk_open):
    made = planned(with_panels(car_with_trunk_open))
    moved = {a.name: a.value for a in made.inputs["body"].assumptions}
    assert len(made.panels) == 6
    for part, (seam, _) in made.panels.items():
        line = made.placed.outlines[seam.name]
        points = [tuple(p) for p in line.points]
        marks = outlines.corners(points, closed=True) if line.corners is None else line.corners
        drawn = [outlines.curve(points, True, list(marks))]
        if seam.view == "plan":  # Only one half may be drawn, or both a little different.
            drawn.append([(x, -y) for x, y in drawn[0]])
        tool = next(s for s in made.recipes[part]["steps"] if s["id"] == "seam")
        if tool["op"] == "loft":  # Square to the skin, see test_cut_meets_the_skin_on_the_line.
            continue
        profile = tool["profile"]
        turned = -1 if seam.view == "side" else 1  # Seen from the side, the sketch looks down.
        off = [
            min(fair.nearest((x, turned * y), line)[0] for line in drawn) for x, y in edge(profile)
        ]
        told = [
            moved.get(f"opening-{seam.name}_evened", 0),
            moved.get(f"{seam.name}_smoothed", 0.5),
        ]
        # Half the gap, the ways that the report states, and what a curve stands out by.
        assert max(off) < PANEL_GAP_MM / 2 + sum(told) + 0.6, part


def test_bar_and_opening_end_in_the_same_curve(open_car):
    made = planned(open_car)
    bar = next(s for s in made.recipes["rear-window-bar"]["steps"] if s["id"] == "seam")
    bay = next(s for s in made.recipes["body"]["steps"] if s["id"] == "opening-rear-bay")

    def curves(step):
        at, found = step["profile"]["start"], []
        for piece in step["profile"]["segments"]:
            if piece["kind"] == "spline":
                found.append([at, *piece["through"], piece["to"]])
            at = piece["to"]
        return found

    assert len(curves(bar)) == 2
    for curve in curves(bar):
        assert curve in curves(bay) or curve[::-1] in curves(bay)


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_bar_and_lid_are_built_between_window_and_trunk(open_car, tmp_path):
    report = vehicle.build_vehicle(
        Blueprint.model_validate(with_lid(open_car)), tmp_path / "out", 1700, lambda *_: None
    )
    assert [c["sentence"] for c in report["checks"] if c["result"] != "pass"] == []
    assert {p["name"] for p in report["parts"]} == {"frame", "body", "lid", "rear-window-bar"}
    assert any("touch: body/rear-window-bar" in c["sentence"] for c in report["checks"])


@pytest.mark.parametrize("room, listed", [(-8, 0), (-14, 1), (-25, 1)])
def test_doors_that_still_overlap_are_listed(room, listed, car_with_doors):
    found = [
        c for c in concerns(planned(leaning_doors(car_with_doors, room))) if "overlap" in c["code"]
    ]
    assert len(found) == listed
    for c in found:
        VehicleConcern.model_validate(c)
        assert c["value"]["amount"] == pytest.approx(-room, abs=1)


@pytest.mark.parametrize("radius", [10, 19, 60])
def test_dense_round_corner_keeps_its_shape(radius):
    arc = [
        (200 + radius * math.cos(k * math.pi / 120), 200 + radius * math.sin(k * math.pi / 120))
        for k in range(61)
    ]
    ring = [(0.0, 0.0), (200.0 + radius, 0.0), *arc, (0.0, 200.0 + radius)]
    thin = panels.thinned(ring)
    assert all(math.dist(p, q) >= 5 for p, q in panels._pairs(thin))
    assert max(abs(outlines.clearance(p, thin)) for p in ring) < 0.8
