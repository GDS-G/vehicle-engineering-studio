"""Places for the build rules come from the lines that were cut, or are left out with a reason."""

import dataclasses
import math

import pytest
from test_panels import planned, shared_line, with_panels

from ves.buildrules.subject import Subject
from ves.generators import outlines, panels, places


def looked(made, **skins):
    """As after measuring: every panel has one face of skin, unless said otherwise."""
    size = {"minimum_mm": [-3000.0] * 3, "maximum_mm": [3000.0] * 3}
    faces = {n: {"faces": 1, "leaning": 0, "within_degrees": 50.0} for n in made.panels} | skins
    found, missing = places.found(made, {"parts": {n: size for n in made.recipes}, "skins": faces})
    stated(made, found, missing)
    return {p["name"]: p for p in found}, {m["name"]: m["reason"] for m in missing}


def stated(made, found, missing):
    """Both lists as the build rules read them."""
    parts = [
        {"name": n, "role": n, "file": f"{n}.step", "sha256": "sha256:" + "0" * 64}
        for n in made.recipes
    ]
    subject = {"vehicle": "car", "parts": parts, "places": found, "left_out": missing}
    return Subject.model_validate(subject)


def test_every_place_of_a_car_with_doors_hood_and_trunk_lid(car_with_trunk_open):
    data = with_panels(car_with_trunk_open)
    data["outlines"] |= {
        k: v for k, v in shared_line(data)["outlines"].items() if k in ("front-door", "rear-door")
    }
    made = planned(data)
    found, missing = looked(made)
    assert set(missing) == {"slope-to-firewall", "windshield-ledge"}  # Not built yet.
    kinds = [p["kind"] for p in found.values()]
    assert {k: kinds.count(k) for k in kinds} == {
        "seam": 6,
        "opening": 1,
        "edge": 1,
        "pillar": 2,
        "arch": 4,
    }
    # The round wall of each wheel arch, so that no rule takes it for a hollow of the skin.
    x, z, radius = made.body.arches["front"]
    left, right = found["arch-front-left"], found["arch-front-right"]
    assert (left["centre"], left["radius_mm"]) == ([x, z], radius)
    assert left["across_mm"][0] > 0 and left["across_mm"][1] > made.body.traced.half
    assert right["across_mm"] == [-left["across_mm"][1], -left["across_mm"][0]]
    assert right["centre"] == left["centre"] and found["arch-rear-left"]["centre"][0] < 0 < x
    # The kernel's own box of a curved skin reaches further than the part. On a sedan it was 16 mm.
    for place in found.values():
        if place["kind"] == "seam":
            assert max(place["skin"]["minimum_mm"]) <= -3100
            assert min(place["skin"]["maximum_mm"]) >= 3100
    trunk = next(c for c in made.body.cuts if c.name == "opening-trunk-bay")
    opening = found["trunk-opening"]
    assert opening["free_down_to_mm"] == trunk.low
    assert [tuple(p) for p in opening["outline"]] == trunk.ring
    # The edge of the roof lies on the skin, at the height of the windshield's upper edge.
    glass = next(c for c in made.body.cuts if c.name == "opening-windshield")
    top = max(z for _, z in glass.ring)
    for x, y in found["roof-front-edge"]["guide"]:
        assert made.body.traced.upper(x, abs(y)) == pytest.approx(top, abs=3)
    ys = [y for _, y in found["roof-front-edge"]["guide"]]
    assert ys == sorted(ys) and ys[0] == -ys[-1]


def test_pillar_lies_between_both_door_openings(car_with_doors):
    made = planned(shared_line(car_with_doors))
    found, _ = looked(made)
    left, right = (found[f"door-pillar-{s}"] for s in ("left", "right"))
    holes = [panels.through(made.body, s) for s in made.body.seams]
    dense = outlines._dense([tuple(p) for p in left["outline"]])
    # On the edge of the openings, never inside them, and as far as they both reach.
    assert min(outlines.clearance(p, h) for p in dense for h in holes) > -0.1
    assert max(min(abs(outlines.clearance(p, h)) for h in holes) for p in left["outline"]) < 0.1
    assert left["outline"] == right["outline"]
    assert left["across_mm"] == [-v for v in reversed(right["across_mm"])]
    assert 0 < left["across_mm"][0] < left["across_mm"][1]


def test_places_without_an_exact_line_are_left_out(car_with_doors):
    data = with_panels(car_with_doors, "front-door")
    made = planned(data)
    found, missing = looked(
        made, **{"front-door-right": {"faces": 2, "leaning": 1, "within_degrees": 50.0}}
    )
    assert {n for n in found if not n.startswith("arch-")} == {
        "seam-front-door-left",
        "seam-front-door-right",
        "roof-front-edge",
    }
    # The check selects two faces and expects three, so it says that it could not look there.
    assert found["seam-front-door-left"]["skin"]["expected_count"] == 1
    assert found["seam-front-door-right"]["skin"]["expected_count"] == 3
    assert "No front and rear door" in missing["door-pillar-left"]
    assert "No trunk opening" in missing["trunk-opening"]


def test_one_unknown_seam_is_left_out_alone(car_with_doors, monkeypatch):
    """The rule check says of a place left out that nobody looked there, and reads the others."""
    made, real = planned(with_panels(car_with_doors, "front-door")), places._seam

    def cut_twice(made, measured, part):
        if part.endswith("-right"):
            raise places.LeftOut("A wheel arch cuts its line in more than two places")
        return real(made, measured, part)

    monkeypatch.setattr(places, "_seam", cut_twice)
    found, missing = looked(made)
    assert [n for n, p in found.items() if p["kind"] == "seam"] == ["seam-front-door-left"]
    assert "more than two places" in missing["seam-front-door-right"]
    assert "seam-front-door-left" not in missing


def test_without_measuring_every_seam_is_left_out_with_the_reason(car_with_doors):
    made = planned(with_panels(car_with_doors, "front-door"))
    found, missing = places.found(made, None, made.recipes, "the kernel did not start")
    subject = stated(made, found, missing)
    # These need no measuring.
    assert [p.name for p in subject.places if p.kind != "arch"] == ["roof-front-edge"]
    assert len([p for p in subject.places if p.kind == "arch"]) == 4
    seams = {p.name: p for p in subject.left_out if p.kind == "seam"}
    assert set(seams) == {"seam-front-door-left", "seam-front-door-right"}
    assert seams["seam-front-door-left"].parts == ["front-door-left", "body"]
    assert all("the kernel did not start" in p.reason for p in seams.values())
    # Without the body only the seams are named: the missing body says the rest.
    found, missing = places.found(made, None, ["frame", "front-door-left"], "no matter")
    assert found == [] and [m["name"] for m in missing] == [
        "seam-front-door-left",
        "seam-front-door-right",
    ]
    assert "The body was not built" in missing[0]["reason"]


def test_seam_of_a_part_that_was_not_built_is_left_out(car_with_doors):
    made = planned(with_panels(car_with_doors, "front-door"))
    size = {"minimum_mm": [-3000.0] * 3, "maximum_mm": [3000.0] * 3}
    skin = {"faces": 1, "leaning": 0, "within_degrees": 50.0}
    there = ["frame", "body", "front-door-left"]
    measured = {"parts": dict.fromkeys(there, size), "skins": {"front-door-left": skin}}
    found, missing = places.found(made, measured)
    assert "seam-front-door-left" in [p["name"] for p in found]
    [lost] = [m for m in missing if m["kind"] == "seam"]
    assert (lost["name"], lost["parts"]) == ("seam-front-door-right", ["front-door-right", "body"])
    assert "The part was not built" in lost["reason"]


def test_welded_panel_has_no_seam_and_is_not_left_out(car_with_doors):
    made = planned(with_panels(car_with_doors, "front-door"))
    seam, side = made.panels["front-door-left"]
    made.panels["front-door-left"] = (dataclasses.replace(seam, touching=[(0.0, 0.0)]), side)
    found, missing = looked(made)
    assert "seam-front-door-left" not in found and "seam-front-door-left" not in missing
    assert "seam-front-door-right" in found


def test_opening_in_the_pillar_leaves_it_out(car_with_doors):
    data = shared_line(car_with_doors)
    lines = data["outlines"]
    ring = [[-1450, 600], [-1410, 600], [-1410, 700], [-1450, 700]]
    lines["slot"] = {k: v for k, v in lines["front-door"].items() if k != "panel"}
    lines["slot"] |= {"use": "opening", "points": ring}
    made = planned(data)
    assert any(c.name == "opening-slot" for c in made.body.cuts)
    _, missing = looked(made)
    assert "opening-slot" in missing["door-pillar-left"]


def test_window_and_trunk_in_one_line_give_no_trunk_place(open_car):
    _, missing = looked(planned(open_car))
    assert "is assumed" in missing["trunk-opening"]


def test_long_shallow_curve_to_the_inside_is_no_bend():
    """The rear edge of a hood below a curved windshield. The check reads it as a curve."""

    def lid(deep: float, wide: float = 1400.0) -> list[tuple[float, float]]:
        # A rectangle whose upper edge sags to the inside by `deep` in the middle, as an arc.
        radius = (wide**2 / 4 + deep**2) / (2 * deep)
        half = math.asin(wide / 2 / radius)
        arc = [
            (radius * math.sin(a), 600.0 + radius * (1 - math.cos(a)) - deep)
            for a in (half - i * half / 20 for i in range(41))
        ]
        return [(-wide / 2, 0.0), (wide / 2, 0.0), *arc]

    shallow, tight = lid(70.0), lid(70.0, 300.0)
    assert sum(t for t in places._turns(shallow) if t < 0) < -20  # In all more than a corner,
    assert places._bends(shallow) == 0  # but nowhere within 300 mm.
    assert places._bends(tight) == 1
    # The length of the stretch does not decide: a long curve with one short bend in it has a bend.
    top = shallow[2:]
    middle = len(top) // 2
    lean = math.tan(math.radians(6.0))
    kinked = [*shallow[:2], *((x, z - 70.0 + abs(x) * lean) for x, z in top)]
    assert places._turns(kinked)[2 + middle] < -10 and places._bends(kinked) == 1


def test_wheel_arch_adds_two_corners_and_an_inward_bend():
    square = [(0.0, 0.0), (400.0, 0.0), (400.0, 400.0), (0.0, 400.0)]
    assert places._bends(square) == 0
    ring, corners = places._bitten(square, (0.0, 0.0), 100.0)
    assert sorted(corners) == [pytest.approx((0, 100)), pytest.approx((100, 0))]
    assert (0.0, 0.0) not in ring and places._bends(ring) == 1
    assert sum(places._turns(ring)) == pytest.approx(360)
    assert all(math.hypot(*p) > 99.9 for p in ring)
    assert places._bitten(square, (1000.0, 0.0), 100.0) == (square, [])
    with pytest.raises(places.LeftOut):
        places._bitten(square, (200.0, 200.0), 250.0)


def test_only_drawn_corners_belong_to_the_design(car_with_doors):
    made = planned(shared_line(car_with_doors))
    front, rear = made.body.seams
    drawn = places._drawn_corners(made.placed.outlines[front.name])
    corners, _ = places.shape_of(made.body, front, drawn)
    assert 4 <= corners <= len(drawn) + 2
    # Two come from the wheel arch alone, if it reaches into the door.
    without, _ = places.shape_of(made.body, front, [])
    assert without in (0, 2) and corners > without
