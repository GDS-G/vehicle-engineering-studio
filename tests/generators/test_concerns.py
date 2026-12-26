"""Places to look at: assumptions that show, and flaws of the design. All data is invented."""

import json
import math
import re
from pathlib import Path

import pytest

from ves.cad.report import CadError
from ves.contracts import VehicleConcern
from ves.generators import build, outlines
from ves.generators.blueprint import Blueprint, Conflict, conflict_ids, find_conflicts
from ves.generators.concerns import _concern, concerns
from ves.generators.curves import interpolate

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures/generators/invented-traced-sedan.json"
KEYS = {
    "id", "kind", "code", "title", "part", "unclear", "assumed", "settle", "value", "field", "view",
    "box_mm", "picture", "camera", "severity", "outline", "conflict",
}  # fmt: skip


@pytest.fixture
def car():
    return json.loads(FIXTURE.read_text("utf-8"))


def found(car, **more):
    listed = concerns(build.plan(Blueprint.model_validate(car)), **more)
    for c in listed:
        assert set(c) == KEYS and c["kind"] in ("unclear", "design")
        assert c["severity"] in ("high", "low")
        VehicleConcern.model_validate(c)
        if c["code"] == "sources_disagree":
            continue  # It names two sources, not a place.
        low, high = c["box_mm"][:3], c["box_mm"][3:]
        assert all(a < b for a, b in zip(low, high, strict=True)), c
    assert len({c["id"] for c in listed}) == len(listed)
    return {c["id"]: c for c in listed}


def test_vehicle_with_every_drawing_has_no_concern(car):
    # The only one: its front view is some 20 mm wider at the hood than its plan.
    assert set(found(car)) == {"moved-plan-width-at-hood"}


def test_unknown_tunnel_is_built_with_an_assumption_and_shown(car):
    del car["dimensions"]["tunnel_half_width"]
    made = build.plan(Blueprint.model_validate(car))
    assert made.left_out() == {}
    assert "tunnel" in {s["id"] for s in made.recipes["frame"]["steps"]}
    tunnel = found(car)["assumed-tunnel_half_width"]
    assert tunnel["part"] == "frame" and 100 < tunnel["value"]["amount"] < 200
    assert tunnel["settle"]
    # The box is the tunnel, not the whole car.
    x0, y0, z0, x1, y1, z1 = tunnel["box_mm"]
    assert y1 == -y0 == pytest.approx(tunnel["value"]["amount"], abs=10)
    assert 800 < x1 - x0 < 2500 and 100 < z1 - z0 < 200


def test_boxes_of_assumptions_show_the_place(car):
    del car["outlines"]["cabin"], car["outlines"]["plan"]
    made = build.plan(Blueprint.model_validate(car))
    whole = made.body.traced
    boxes = {k: c["box_mm"] for k, c in found(car).items() if c["code"] == "assumed"}
    cabin = boxes["assumed-roof_section"]
    assert cabin[2] > 700 and cabin[3] < whole.nose - 800
    nose = boxes["assumed-end_bow"]
    assert nose[0] > whole.nose - 400 and nose[3] == pytest.approx(whole.nose, abs=0.1)


def test_drawing_against_a_written_size(car):
    car["dimensions"]["height"]["value"] = 1480.0
    roof = found(car)["moved-side-roof"]
    assert roof["value"]["amount"] == pytest.approx(40, abs=1)
    assert (roof["view"], roof["field"]) == ("side", "outline:side")
    assert roof["box_mm"][2] > 700  # The upper half of the vehicle.
    assert roof["picture"] is None
    car["outlines"]["side"]["picture_sha256"] = "sha256:" + "5" * 64
    roof = found(car)["moved-side-roof"]
    assert roof["picture"] == {"sha256": "sha256:" + "5" * 64, "box_px": None}


def test_track_wider_than_the_body_is_a_flaw_of_the_design(car):
    car["dimensions"]["front_track"]["value"] = 1900.0
    listed = concerns(build.plan(Blueprint.model_validate(car)))
    [track] = [c for c in listed if c["kind"] == "design"]
    assert track["code"] == "track_wider_than_body" and track["field"] == "front_track_mm"
    assert track["box_mm"][0] > 0


def test_tyres_that_stand_out_are_a_flaw_of_the_design(car):
    car["dimensions"]["tyre_width"]["value"] = 325.0
    out = found(car)["tyres-front"]
    track, wide = (car["dimensions"][n]["value"] for n in ("front_track", "body_width"))
    assert out["kind"] == "design"
    assert out["value"]["amount"] == pytest.approx((track + 325 - wide) / 2, abs=0.1)


@pytest.mark.parametrize("view", ["front", "rear"])
@pytest.mark.parametrize("ground", [0, 2])
def test_drawing_down_to_the_ground_keeps_its_heights(car, view, ground):
    seen = {k: v for k, v in car["outlines"]["cabin"].items() if k not in ("x", "drawing")}
    points = [[840, ground], [848, 100], *seen["points"][1:]]
    seen |= {"use": "silhouette", "view": view, "points": points}
    car["outlines"]["ahead"] = seen
    made = build.plan(Blueprint.model_validate(car))
    before = max(z for _, z in points)
    after = made.placed.outlines["ahead"].points
    scale = made.placed.size("height") / before
    for (_, z), (_, new) in zip(points[1:], after[1:], strict=True):
        assert new == pytest.approx(z * scale, abs=2)
    assert not [m for m in made.moved if m.outline == "ahead" and m.place == "underside"]


@pytest.mark.parametrize("coarse", ["front", "rear"])
@pytest.mark.parametrize("count", [6, 8, 10, 14])
def test_the_same_drawing_with_few_and_many_points_does_not_differ(car, count, coarse):
    seen = {k: v for k, v in car["outlines"]["cabin"].items() if k not in ("x", "drawing")}
    fine, way = seen["points"], [0.0]
    for a, b in zip(fine, fine[1:], strict=False):
        way.append(way[-1] + math.dist(a, b))
    stops = [way[-1] * i / (count - 1) for i in range(count)]
    clicks = [fine[min(range(len(way)), key=lambda i: abs(way[i] - s))] for s in stops]
    for view in ("front", "rear"):
        points = clicks if view == coarse else fine
        line = seen | {"use": "silhouette", "view": view, "points": points, "corners": []}
        car["outlines"][view] = line
    assert "front-against-rear" not in found(car)


def test_front_and_rear_drawing_that_differ(car):
    seen = {k: v for k, v in car["outlines"]["cabin"].items() if k not in ("x", "drawing")}
    seen |= {"use": "silhouette", "view": "front"}
    points = [[y - 25 if 600 < z < 900 else y, z] for y, z in seen["points"]]
    car["outlines"] |= {"ahead": seen, "behind": seen | {"view": "rear", "points": points}}
    differs = found(car)["front-against-rear"]
    # Both are first fitted to the written width. The rear one is left with 902 of 905 mm at its
    # widest place, so fitting makes it 3 mm wider.
    assert differs["value"]["amount"] == pytest.approx(-22, abs=0.5)
    assert 450 < differs["box_mm"][2] < differs["box_mm"][5] < 1100
    assert "front drawing counts" in differs["assumed"]


def test_place_where_the_body_leaves_the_drawing(car):
    check = {
        "check": "body: distance to the side outline, largest",
        "result": "fail",
        "measured": -23.4,
        "at": [1200.0, 0.0, 700.0],
        "body_is": "too small there",
    }
    off = found(car, checks=[check])["off-side"]
    assert off["box_mm"] == [1050, -150, 550, 1350, 150, 850]
    assert "23 mm too small there" in off["unclear"]


def test_proposed_section(car):
    car["outlines"]["hood"]["basis"] = "proposed"
    assert found(car)["proposed-hood"]["code"] == "proposed_outline"


def pickup(**changes):
    data = json.loads((FIXTURE.parent / "invented-ladder-pickup.json").read_text("utf-8"))
    data |= {"rail_path": None, "members": []}
    for name in ("rail_width", "rail_height"):
        del data["dimensions"][name]
    for name, value in changes.items():
        if value is None:
            del data["dimensions"][name]
        else:
            data["dimensions"][name]["value"] = value
    return data


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"floor_height": None},
        {"front_track": 1500.0},
        {"ground_clearance": 300.0, "tyre_diameter": 700.0},
    ],
)
def test_ladder_frame_that_no_drawing_shows_is_assumed(changes):
    made = build.plan(Blueprint.model_validate(pickup(**changes)))
    assert made.failed == {} and made.left_out() == {}
    size = made.placed.size
    [loft] = [s for s in made.recipes["frame"]["steps"] if s["id"] == "rail-left-1"]
    profile = loft["sections"][0]["profile"]
    y, z = profile["center"]
    clear = min(size("front_track"), size("rear_track")) / 2 - size("tyre_width") / 2
    assert y + profile["width"] / 2 <= clear - 39
    assert z - profile["height"] / 2 >= size("ground_clearance")
    listed = {c["id"]: c for c in concerns(made)}
    assert listed["assumed-rail_path"]["part"] == "frame"


@pytest.mark.cad
def test_assumed_ladder_frame_is_built_and_clears_the_body(tmp_path):
    pytest.importorskip("build123d")
    report = build.build(Blueprint.model_validate(pickup()), tmp_path / "out", 900)
    assert [c for c in report["checks"] if c["result"] != "pass"] == []
    assert report["result"] == "pass"
    assert "assumed-rail_path" in {c["id"] for c in report["concerns"]}


def test_numbers_that_are_none_never_reach_the_list():
    whole, broken = [0, 0, 0, 1, 1, 1], [0, 0, 0, 1, float("inf"), 1]
    for bad in (float("nan"), float("inf")):
        made = _concern("a", "unclear", "b", "c", value={"amount": bad, "unit": "mm"}, box_mm=whole)
        assert made["value"] is None and made["box_mm"] == whole
    assert _concern("a", "unclear", "b", "c", box_mm=broken)["box_mm"] is None


def test_planned_part_that_failed_is_a_high_concern(car):
    listed = found(car, failed={"body": "The file read back as an invalid solid"})
    first = next(iter(listed.values()))
    assert (first["id"], first["code"], first["severity"]) == (
        "missing-body",
        "part_missing",
        "high",
    )
    assert "invalid solid" in first["unclear"] and first["part"] == "body"


def test_severity(car):
    del car["dimensions"]["tunnel_half_width"], car["outlines"]["plan"]
    listed = found(car)
    assert listed["assumed-tunnel_half_width"]["severity"] == "low"  # Hidden, though over 10 mm.
    assert listed["assumed-end_bow"]["severity"] == "high"
    car["dimensions"]["height"]["value"] = 1480.0  # 40 mm away from the drawing.
    failed = [{"check": "body: pillar, least", "result": "fail", "measured": 0.0, "at_least": 20.0}]
    listed = list(found(car, failed={"frame": "Its solid was invalid"}, checks=failed).values())
    assert next(c for c in listed if c["id"] == "moved-side-roof")["severity"] == "high"
    # A missing part, then a broken rule, then the largest differences.
    assert [c["code"] for c in listed[:2]] == ["part_missing", "check_failed"]
    off = [c["value"]["amount"] for c in listed[2:] if c["severity"] == "high" and c["value"]]
    assert off == sorted(off, reverse=True)
    ranks = [c["severity"] for c in listed]
    assert ranks == sorted(ranks)  # High ones first.


def test_conflict_is_listed_once_and_named_by_its_id(car):
    car["dimensions"]["height"]["value"] = 1480.0
    blueprint = Blueprint.model_validate(car)
    conflicts = find_conflicts(blueprint)
    ids = [i for i, _ in conflict_ids(conflicts)]
    assert "drawing-height" in ids
    listed = found(car, conflicts=conflicts)
    assert listed["moved-side-roof"]["conflict"] == "drawing-height"
    assert "conflict-drawing-height" not in listed
    named = [c["conflict"] for c in listed.values() if c["conflict"]]
    assert sorted(named) == sorted(ids)
    twice = [Conflict(subject="height", detail=d) for d in ("one", "other")]
    assert [i for i, _ in conflict_ids(twice)] == ["height", "height-2"]


def test_contact_and_shared_space_are_told_apart(car):
    checks = [
        {"check": "no overlap: frame/body", "result": "fail", "gap_mm": 0.0, "overlap_mm3": 2500.0},
        {"check": "does not touch: body/tyre", "result": "fail", "gap_mm": 0.0, "overlap_mm3": 0.0},
        {"check": "no overlap: body/tyre", "result": "pass", "gap_mm": 0.0, "overlap_mm3": 0.0},
    ]
    listed = concerns(build.plan(Blueprint.model_validate(car)), checks)
    codes = {c["code"]: c for c in listed}
    assert set(codes) == {"parts_overlap", "parts_touch", "drawing_against_size"}
    assert "2.50 cubic" in codes["parts_overlap"]["unclear"]


def test_sources_a_little_apart_do_not_hide_what_matters(car):
    conflicts = [
        Conflict(subject="length", detail="A little", apart_mm=9.0),
        Conflict(subject="height", detail="Far", apart_mm=16.0),
    ]
    listed = found(car, conflicts=conflicts)
    assert listed["conflict-length"]["severity"] == "low"
    assert listed["conflict-height"]["severity"] == "high"
    assert list(listed).index("conflict-height") < list(listed).index("conflict-length")


def test_every_failed_check_is_named(car):
    checks = [
        {"check": "body: pillar, least", "result": "fail", "measured": 0.0, "at_least": 20.0},
        {"check": "body: length", "result": "pass", "measured": 4780.0},
        {"check": "body: height", "result": "not_measured"},
    ]
    listed = found(car, checks=checks)
    [pillar] = [c for c in listed.values() if c["code"] == "check_failed"]
    assert (pillar["part"], pillar["severity"]) == ("body", "high")
    assert pillar["title"] == "Pillar, least"
    assert pillar["unclear"] == "It is 0 mm, not at least 20 mm"


@pytest.mark.parametrize("factor", [1.1, 1.3])
def test_section_wider_than_the_vehicle_is_named_with_its_own_width(car, factor):
    """For example a front drawing with its mirrors. The body cannot follow it."""
    drawn = max(p[0] for p in car["outlines"]["hood"]["points"]) * factor
    for p in car["outlines"]["hood"]["points"]:
        p[0] *= factor
    conflicts = find_conflicts(Blueprint.model_validate(car))
    listed = found(car, conflicts=conflicts)
    [moved] = [c for c in listed.values() if c["conflict"] == "section-hood-plan"]
    xs, ys = zip(*sorted(car["outlines"]["plan"]["points"]), strict=True)
    plan = interpolate(xs, ys, car["outlines"]["hood"]["x"])
    assert moved["value"]["amount"] == pytest.approx(drawn - plan, abs=3)
    assert moved["severity"] == "high"
    wide = re.search(r"The section is (\d+) mm wide, more than the whole", moved["assumed"])
    assert float(wide[1]) == pytest.approx(2 * drawn, abs=2)  # The smooth line is measured.
    assert "1810 mm" in moved["assumed"]
    [conflict] = [c for c in conflicts if c.subject == "section-hood-plan"]
    assert "1810.0 mm is used" in conflict.detail and "section is used" not in conflict.detail


def test_line_that_is_off_only_on_average_is_named_too(car):
    line = "body: distance to the cabin outline"
    average = {"check": f"{line}, average", "measured": 3.9, "expected": 0.0, "tolerance": 2.0}
    largest = {"check": f"{line}, largest", "expected": 0.0, "tolerance": 10.0, "at": [0, 0, 900]}
    near = [average | {"result": "fail"}, largest | {"result": "pass", "measured": 6.0}]
    [failed] = [c for c in found(car, checks=near).values() if c["code"] == "check_failed"]
    assert failed["unclear"] == "It is 3.9 mm, not 0 mm, with a limit of 2 mm"
    more = {"measured": 14.0, "body_is": "too large there"}
    far = [average | {"result": "fail"}, largest | {"result": "fail"} | more]
    listed = found(car, checks=far)
    assert "off-cabin" in listed  # Named once, with its worst place.
    assert not [c for c in listed.values() if c["code"] == "check_failed"]


def test_fault_of_the_program_is_not_blamed_on_the_drawing():
    own = build.in_words(CadError("invalid_report", "No solid", "skin"))
    assert "not of the drawings (invalid_report, step skin)" in own
    moved = "centroid_mm deviates by 0.000176; limit 0.0001"
    told = build.in_words(CadError("roundtrip_mismatch", moved))
    assert "its centre moved by 0.000176 mm, limit 0.000100 mm" in told
    assert "none is sure to" in told and "broken" not in told
    assert "none is sure" in build.in_words(CadError("roundtrip_mismatch", "faces changed"))
    drawn = build.in_words(CadError("invalid_profile", "Crosses itself", "skin"))
    assert drawn == "one of its lines or profiles cannot be used"


def test_a_section_and_the_side_view_that_disagree_are_named_with_their_place(car):
    names = [n for n, o in car["outlines"].items() if o["use"] == "section" and "hood" in n]
    line = car["outlines"][names[0]]
    line["points"] = [[y, 0.94 * z] for y, z in line["points"]]
    blueprint = Blueprint.model_validate(car)
    said = found(car, conflicts=find_conflicts(blueprint))
    concern = said[f"conflict-section-{names[0]}-side"]
    station = line["x"] + blueprint.size("wheelbase") / 2
    assert concern["severity"] == "high" and concern["value"]["amount"] > 10
    assert concern["outline"] == names[0] and concern["view"] == "front"
    assert concern["box_mm"][0] < station < concern["box_mm"][3]
    assert names[0] in concern["unclear"] and "side outline" in concern["unclear"]
    # Here the side beside the section stays smooth, so nothing is said about a hollow.
    assert "below a straight line" not in concern["assumed"]


def test_a_hollow_beside_a_section_that_disagrees_is_told_with_its_depth_and_place():
    """Moved back by 250 mm, the hood section lies 45 mm under the side view: 29 mm of hollow."""
    car = json.loads(FIXTURE.with_name("invented-traced-hatchback.json").read_text("utf-8"))
    [name] = [n for n, o in car["outlines"].items() if o["use"] == "section" and "hood" in n]
    car["outlines"][name]["x"] -= 250
    blueprint = Blueprint.model_validate(car)
    said = concerns(build.plan(blueprint), conflicts=find_conflicts(blueprint))
    [concern] = [c for c in said if c["id"] == f"conflict-section-{name}-side"]
    station = car["outlines"][name]["x"] + blueprint.size("wheelbase") / 2
    words = r"lies (\d+) mm below a straight line along the car, at x = (-?\d+) mm and z = (\d+)"
    deep, x, z = (float(v) for v in re.search(words, concern["assumed"]).groups())
    assert deep == pytest.approx(29, abs=2) and 0 < station - x < 150 and 750 < z < 850
    traced = build.plan(blueprint).body.traced
    measured = outlines.hollow_along(traced, station - 400, station + 400)
    assert measured == pytest.approx((deep, x, z), abs=0.5)
    # The lines of the measure end where the side ends, so the hood itself is no hollow.
    assert outlines.hollow_along(traced, station + 100, station + 400)[0] < 3
