"""Places to look at: assumptions that show, and flaws of the design. All data is invented."""

import json
import math
from pathlib import Path

import pytest

from ves.contracts import VehicleConcern
from ves.generators import build
from ves.generators.blueprint import Blueprint
from ves.generators.concerns import _concern, concerns

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures/generators/invented-traced-sedan.json"
KEYS = {
    "id", "kind", "code", "title", "part", "unclear", "assumed", "settle", "value", "field", "view",
    "box_mm", "picture", "camera",
}  # fmt: skip


@pytest.fixture
def car():
    return json.loads(FIXTURE.read_text("utf-8"))


def found(car, **more):
    listed = concerns(build.plan(Blueprint.model_validate(car)), **more)
    for c in listed:
        assert set(c) == KEYS and c["kind"] in ("unclear", "design")
        low, high = c["box_mm"][:3], c["box_mm"][3:]
        assert all(a < b for a, b in zip(low, high, strict=True)), c
        VehicleConcern.model_validate(c)
    assert len({c["id"] for c in listed}) == len(listed)
    return {c["id"]: c for c in listed}


def test_vehicle_with_every_drawing_has_no_concern(car):
    assert found(car) == {}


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
