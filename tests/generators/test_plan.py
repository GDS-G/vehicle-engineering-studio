"""Recipes, assumptions and curves, without the CAD kernel. All data is invented."""

import json
import math
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest

from ves.cad.recipe import Recipe
from ves.contracts import VehicleConcern
from ves.generators import body_shape, build, frame, outlines, steps
from ves.generators.__main__ import main
from ves.generators.blueprint import FEATURE_LINES, Blueprint, _shifted, load_blueprint, placed
from ves.generators.concerns import concerns
from ves.generators.curves import (
    Knot,
    corners,
    fair,
    interpolate,
    offset_inward,
    running_median,
    spread,
    through,
)
from ves.generators.inputs import Inputs
from ves.generators.outlines import apart
from ves.outline import chords

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures/generators"
NAMES = ["ladder-wagon", "ladder-pickup", "unibody-sedan", "unibody-van"]


def read(name):
    return json.loads((FIXTURES / f"invented-{name}.json").read_text("utf-8"))


def without(data, *names):
    for name in names:
        data["dimensions"].pop(name, None)
        data["points"].pop(name, None)
    return Blueprint.model_validate(data)


def ahead(made):
    """From the front axle, the origin of the blueprint, to the origin of the project."""
    return made.blueprint.size("wheelbase") / 2


def assumed(made, part):
    return {a.name for a in made.inputs[part].assumptions}


@pytest.mark.parametrize("name", NAMES)
def test_both_parts_are_planned_the_same_way_each_time(name):
    blueprint = load_blueprint(FIXTURES / f"invented-{name}.json")
    made = build.plan(blueprint)
    assert set(made.recipes) == {"frame", "body"} and made.failed == {}
    recipes = {k: Recipe.model_validate(v) for k, v in made.recipes.items()}
    assert recipes["frame"].part_id != recipes["body"].part_id
    assert all(r.purpose == "synthetic_test" for r in recipes.values())
    assert build.plan(blueprint).recipes == made.recipes


def test_every_assumption_is_reported_and_blueprint_values_are_not():
    made = build.plan(without(read("unibody-sedan"), "belt_height"))
    record = made.record()["parts"]["body"]
    names = {a["name"] for a in record["assumptions"]}
    assert {"belt_height", "wall_thickness"} <= names
    assert "belt_height" not in record["used"] and record["used"]["height"] == 1440
    assert not names & set(record["used"])
    assert all(a["reason"] for a in record["assumptions"])
    parameters = made.recipes["body"]["parameters"]
    assert parameters["height"] == 1440 and "assumed.belt_height" in parameters
    assert {v["origin"] for v in record["feature_lines"].values()} == {"assumed"}


def test_missing_input_skips_one_part_and_names_the_field():
    made = build.plan(without(read("ladder-wagon"), "windshield_base"))
    assert set(made.recipes) == {"frame"}
    assert made.failed == {"body": ["windshield_base.x", "windshield_base.z"]}
    assert made.record()["parts"]["body"]["generated"] is False


def test_missing_tyres_skip_the_arches_only():
    made = build.plan(without(read("unibody-sedan"), "tyre_diameter"))
    assert "body" in made.recipes
    skipped = {s.step: s.missing for s in made.inputs["body"].skipped}
    assert skipped["wheel-arches"] == ["tyre_diameter"]


def test_traced_line_replaces_only_its_own_assumption():
    data = read("unibody-sedan")
    line = {
        "source": "invented",
        "basis": "traced",
        "crease": False,
        "points": [[930, 830, 640], [-1400, 915, 800], [-3850, 850, 780]],
    }
    plain = build.plan(Blueprint.model_validate(data)).body
    made = build.plan(Blueprint.model_validate(data | {"feature_lines": {"shoulder": line}}))
    assert made.body.at("shoulder", ahead(made) - 1400) == pytest.approx((915, 800))
    for name in set(FEATURE_LINES) - {"shoulder"}:
        assert made.body.at(name, -1400) == plain.at(name, -1400)
    lines = made.record()["parts"]["body"]["feature_lines"]
    assert lines["shoulder"] == {"origin": "traced", "crease": False}


def test_regions_cover_the_section_between_neighbouring_lines():
    pairs = list(zip(FEATURE_LINES, FEATURE_LINES[1:], strict=False))
    assert body_shape.REGIONS["underside"] == ("rocker", "rocker")
    assert list(body_shape.REGIONS.values())[1:] == pairs


def test_sections_keep_every_break_of_the_profile():
    shape = body_shape.shape(
        Inputs(placed(load_blueprint(FIXTURES / "invented-unibody-sedan.json")))
    )
    stations = {x for span in shape.spans for x in span}
    assert {shape.windshield[0][0], shape.windshield[1][0], shape.cab_end} <= stations
    assert max(stations) > shape.nose and min(stations) < shape.tail


def test_private_output_stays_out_of_a_checkout(tmp_path):
    data = read("unibody-sedan") | {"purpose": "preliminary_test"}
    data["sources"][0]["kind"] = "specification"
    blueprint = Blueprint.model_validate(data)
    (tmp_path / "repo/.git").mkdir(parents=True)
    with pytest.raises(build.GeneratorError, match="outside any Git checkout"):
        build.write_plan(build.plan(blueprint), tmp_path / "repo/Build/x")
    assert not (tmp_path / "repo/Build").exists()
    build.check_output(Blueprint.model_validate(read("unibody-sedan")), tmp_path / "repo/x")


def test_checks_fail_on_wrong_sizes_and_overlaps():
    made = build.plan(load_blueprint(FIXTURES / "invented-unibody-sedan.json"))

    def part(minimum, maximum, mirror=0.01):
        return {"minimum_mm": minimum, "maximum_mm": maximum, "mirror_mm": mirror}

    good = {
        "body": part((-3850 + 1395, -920, 145), (930 + 1395, 920, 1440)),
        "frame": part((-1600, -700, 145), (1400, 0, 0)),
    }

    def failed(checks):
        return {c["check"] for c in checks if c["result"] == "fail"}

    checks = build._size_checks(made.blueprint, good)
    assert failed(checks) == set()
    assert all(c["mesh_tolerance"] == 0.2 for c in checks if "mirror" not in c["check"])
    long = good | {"body": part((-3850 + 1395, -920, 145), (940 + 1395, 920, 1440))}
    assert failed(build._size_checks(made.blueprint, long)) == {
        "body: length",
        "body: front_overhang",
    }
    low = good | {"frame": part((-3000, -700, 120), (0, 0, 0))}
    assert failed(build._size_checks(made.blueprint, low)) == {
        "frame: not below the ground clearance"
    }
    crooked = good | {"body": part((-3850 + 1395, -920, 145), (930 + 1395, 920, 1440), 0.4)}
    assert failed(build._size_checks(made.blueprint, crooked)) == {"body: left and right mirror"}
    clear, touching = {"gap_mm": 4.0, "overlap_mm3": 0.0}, {"gap_mm": 0.0, "overlap_mm3": 0.0}
    deep = {"gap_mm": 0.0, "overlap_mm3": 5e5}
    found = {
        "heights": {"top-3": [0.0, 0.4, 5.0, 0.2, 0.1], "side_panel-3": [0.0, 1.0, 2.0, 3.0, 4.0]},
        "walls": {},
        "depths": {},
        "points": {"windshield_base": 0.1, "windshield-opening": 2.0},
        "skin": {"roof@-1500": -9.0},
        "pairs": {"frame/body": touching, "body/tyre": deep, "body/ok": clear, "body/moved": clear},
    }
    assert failed(build._fit_checks(made, found, {}, {"body/moved": "must overlap"})) == {
        "body: no waves between stations, worst at top-3",
        "body: windshield-opening is open",
        "body: feature lines, worst at roof@-1500",
        "does not touch: frame/body",
        "no overlap: body/tyre",
        "control: must overlap",
    }
    unsure = clear | {"gap_mm": 0.0, "doubt": "Too many triangles"}
    pairs = {"a/b": unsure, "a/c": unsure | {"overlap_mm3": 5e5}}
    checks = build._fit_checks(made, found | {"pairs": pairs}, {}, {})
    checks = {c["check"]: c for c in checks if c["check"].startswith("no overlap")}
    assert checks["no overlap: a/b"]["result"] == "not_measured"
    assert checks["no overlap: a/b"]["reason"] == "Too many triangles"
    assert checks["no overlap: a/c"]["result"] == "fail"


@pytest.fixture
def outside():
    """A folder outside this checkout, where imported blueprints may be written."""
    with tempfile.TemporaryDirectory() as folder:
        yield Path(folder)


def test_wave_height_ignores_a_steady_slope():
    assert build.wave_height([0, 2, 4, 6]) == 0
    assert build.wave_height([0, 4, 0, 1]) == 4
    assert build.wave_height([3, 0, 2]) == 2
    checks = build._wave_checks({"top-1": [0.0, 0.1, 0.0], "top-2": [0.0, None, 0.0]})
    assert [c["result"] for c in checks] == ["fail", "pass", "pass"]


def test_waves_are_measured_on_side_shoulder_and_roof():
    for name in ("unibody-sedan", "ladder-pickup"):
        lines = build._surface_lines(build.plan(load_blueprint(FIXTURES / f"invented-{name}.json")))
        assert {n.rsplit("-", 1)[0] for n in lines} == {"side_panel", "shoulder", "top"}
        for samples in lines.values():
            assert all(abs(math.hypot(*direction) - 1) < 1e-9 for _, direction in samples)


def test_extra_lines_become_ridges_and_grooves_on_both_sides():
    data = read("unibody-sedan")
    plain = build.plan(Blueprint.model_validate(data | {"accent_lines": {}})).recipes["body"]
    made = build.plan(Blueprint.model_validate(data)).recipes["body"]
    added = {s["id"]: s for s in made["steps"] if s["id"].startswith("accent-")}
    names = {n for n in data["accent_lines"] if any(i.startswith(f"accent-{n}") for i in added)}
    assert names == {"hood-ridge", "side-groove", "front-flare", "rear-flare"}
    by_id = {s["id"]: s for s in made["steps"]}
    assert all("groove" not in t for t in by_id["skin-ridged"]["tools"])
    assert all("groove" in t for t in by_id["skin-lined"]["tools"])
    lefts = [s for i, s in added.items() if i.endswith("left")]
    assert len(lefts) * 2 == len(added)
    for left in lefts:
        number = int(left["id"].split("-")[-2]) + 1
        right = added[f"accent-{'-'.join(left['id'].split('-')[1:-2])}-{number}-right"]
        for a, b in zip(left["sections"], right["sections"], strict=True):
            (x, y, z), mirrored = (s["placement"]["translation_mm"] for s in (a, b))
            assert mirrored == [x, -y, z]
    # The main surface does not change when lines are added.
    main = [s for s in plain["steps"] if s["id"].startswith("skin")]
    assert all(by_id[s["id"]] == s for s in main)


def test_extra_line_that_cannot_be_built_is_skipped():
    data = read("unibody-sedan")
    line = data["accent_lines"]["side-groove"]
    deep = [[x, y - 30, z] for x, y, z in line["points"]]
    data["accent_lines"] = {"deep": line | {"points": deep}}
    made = build.plan(Blueprint.model_validate(data))
    assert [s.step for s in made.inputs["body"].skipped] == ["accent-deep"]
    assert not any(s["id"].startswith("accent") for s in made.recipes["body"]["steps"])
    refused = data | {
        "accent_lines": {"right": line | {"points": [[0, -900, 500], [9, -900, 500]]}}
    }
    with pytest.raises(ValueError, match="left half"):
        Blueprint.model_validate(refused)


def test_command_line(outside, capsys, monkeypatch):
    def run(*args):
        monkeypatch.setattr("sys.argv", ["ves.generators", *map(str, args)])
        code = main()
        return code, *capsys.readouterr()

    source, blueprint = FIXTURES / "invented-source.json", outside / "wagon.json"
    assert run("list", "--source", source)[1].splitlines()[-1] == "Invented Wagon"
    assert (
        run("import", "--source", source, "--vehicle", "Invented Wagon", "--output", blueprint)[0]
        == 0
    )
    code, out, _ = run("plan", "--blueprint", blueprint, "--output", outside / "plan")
    assert code == 0 and json.loads(out)["purpose"] == "preliminary_test"
    assert (outside / "plan/body-recipe.json").is_file()
    code, _, error = run("plan", "--blueprint", blueprint, "--output", outside / "plan")
    assert code == 1 and json.loads(error)["code"] == "output_exists"
    code, _, error = run("plan", "--blueprint", outside / "none", "--output", outside / "x")
    assert code == 1 and json.loads(error)["code"] == "invalid_blueprint"


def test_long_joins_are_split():
    tools = [f"t{i}" for i in range(130)]
    made = steps.combine_all("union", "frame", "first", tools)
    assert [s["id"] for s in made] == ["frame-1", "frame-2", "frame"]
    assert [s["target"] for s in made] == ["first", "frame-1", "frame-2"]
    assert [t for s in made for t in s["tools"]] == tools


def test_curve_has_corners_and_no_overshoot():
    curve = through([Knot(0, 0), Knot(10, 5, True), Knot(20, 5), Knot(30, 0)])
    assert [curve(x) for x in (0, 10, 20, 30)] == pytest.approx([0, 5, 5, 0])
    assert all(4.999 <= curve(x / 10) <= 5.001 for x in range(100, 201))
    before, after = curve(10) - curve(9.99), curve(10.01) - curve(10)
    assert before > 0.001 and abs(after) < 1e-6


def test_curve_helpers():
    stations = spread(0, -1000, 300, 5, 9)
    assert stations[0] == 0 and stations[-1] == -1000 and len(stations) == 5
    assert running_median([1, 1, 9, 1, 1], 2)[1:4] == [1, 1, 1]
    assert interpolate([0, 10], [0, 100], 2.5) == 25 and interpolate([0, 10], [0, 100], 11) == 100
    square = [(0, 0), (10, 0), (10, 10), (0, 10)]
    moved = offset_inward(square, [1] * 4)
    assert [v for p in moved for v in p] == pytest.approx([1, 1, 9, 1, 9, 9, 1, 9])


@pytest.mark.parametrize(
    ("part", "name", "axis", "value", "used"),
    [
        ("frame", "floor_kick_up", "x", -600, -1060),
        ("frame", "sill_half_width", None, 900, None),
        ("body", "roof_length", None, 400, None),
        ("body", "roof_length", None, 3500, None),
        ("body", "hood_width", None, 2600, None),
        ("body", "a_pillar_base", "z", 1200, None),
    ],
)
def test_value_that_cannot_be_used_is_recorded(part, name, axis, value, used):
    data = read("unibody-sedan")
    if axis:
        other = {k: None for k in "xyz"} | {"source": "invented", "basis": "proposed"}
        point = other | data["points"].get(name, {}) | {axis: value}
        unknown = None in (point["x"], point["y"], point["z"])
        data["points"][name] = point | {"reason": "Not given" if unknown else None}
    else:
        size = {"value": value, "source": "invented", "basis": "proposed"}
        data["dimensions"][name] = size
    made = build.plan(Blueprint.model_validate(data))
    label = f"{name}.{axis}" if axis else name
    (found,) = (c for c in made.inputs[part].changed if c.name == label)
    move = ahead(made) if axis == "x" else 0
    assert found.given == value + move and abs(found.used - found.given) > 0.05 and found.reason
    assert used is None or found.used == used + move
    assert f"changed.{label}" in made.recipes[part]["parameters"]
    assert made.record()["parts"][part]["changed"]
    if name == "roof_length":
        assert made.body.backlight[1][0] > made.body.backlight[0][0] > made.body.tail
        subjects = {c["subject"] for c in made.record()["conflicts"]}
        assert ("roof_length" in subjects) == (value == 3500)


def test_vehicle_with_a_part_left_out_is_not_complete():
    data = read("unibody-van") | {"construction": None}
    made = build.plan(Blueprint.model_validate(data))
    assert made.left_out() == {"frame": ["construction"]}
    whole = build.plan(load_blueprint(FIXTURES / "invented-unibody-van.json"))
    assert whole.left_out() == {}  # A van has no rear window; that is not missing data.
    ladder = read("ladder-pickup") | {"members": []}
    made = build.plan(Blueprint.model_validate(ladder))
    assert made.left_out() == {}  # Nobody drew them, so usual ones are assumed.
    assumed = {a.name for a in made.inputs["frame"].assumptions}
    assert {"crossmembers", "body_mounts"} <= assumed and "rail_path" not in assumed


def test_frame_marks_notice_a_missing_place():
    made = build.plan(load_blueprint(FIXTURES / "invented-ladder-pickup.json"))
    ends = {"minimum_mm": [made.frame.rear, 0, 0], "maximum_mm": [made.frame.front, 0, 0]}
    found = {
        "parts": {"frame": ends},
        "points": {f"frame {name}": 0.0 for name in made.frame.marks},
    }
    checks = build._frame_checks(made, found)
    assert all(c["result"] == "pass" for c in checks)
    names = {c["check"].partition(",")[0] for c in checks}
    assert {"frame: rear end", "frame: rail-bottom", "frame: body-mount-1"} <= names
    found["points"]["frame crossmember-2 front"] = 40.0
    failed = [c["check"] for c in build._frame_checks(made, found) if c["result"] == "fail"]
    assert failed == ["frame: crossmember-2 front"]


def test_main_line_on_the_right_side_is_refused():
    line = {
        "source": "invented",
        "basis": "traced",
        "points": [[930, -830, 640], [-3850, 850, 780]],
    }
    with pytest.raises(ValueError, match="left half"):
        Blueprint.model_validate(read("unibody-sedan") | {"feature_lines": {"shoulder": line}})


def test_rail_has_a_section_at_each_bend():
    line = [
        (0, 0, 0),
        (40, 0, 0),
        (80, 0, 0),
        (120, 30, 0),
        (160, 60, 0),
        (200, 60, 9),
        (240, 60, 0),
    ]
    assert frame._bends(line, 0.5) == [0, 80, 160, 200, 240]
    assert frame._bends(line, 100) == [0, 240]

    steps = build.plan(load_blueprint(FIXTURES / "invented-ladder-pickup.json")).recipes["frame"][
        "steps"
    ]
    lofts = [s for s in steps if s["id"].startswith("rail-left")]
    assert all(s["ruled"] and len(s["sections"]) <= 32 for s in lofts)
    for first, second in zip(lofts, lofts[1:], strict=False):
        assert first["sections"][-1] == second["sections"][0]


def test_built_rail_follows_a_bumpy_trace_within_the_tolerance():
    """Brackets push the traced edge out in places, and the rail turns in sharply at the front."""
    data = read("ladder-pickup")
    front, rear = (data["rail_path"]["points"][i][0] for i in (0, -1))
    points = []
    for i in range(int((front - rear) / 20) + 1):
        x = front - 20 * i
        y = 520.0 - 1.4 * max(x - (front - 250), 0) + 0.8 * max(x - (front - 130), 0)
        bump = 90.0 if any(abs(x - at) < 90 for at in (-600, -1500, -2600)) else 0.0
        points.append([x, y + bump, 640.0])
    data["rail_path"]["points"] = points
    made = build.plan(Blueprint.model_validate(data))
    sections = [
        (s["placement"]["translation_mm"][0], *s["profile"]["center"])
        for step in made.recipes["frame"]["steps"]
        if step["id"].startswith("rail-left")
        for s in step["sections"]
    ]
    sections = sorted(set(sections))
    xs, ys = [s[0] for s in sections], [s[1] for s in sections]
    width = data["dimensions"]["rail_width"]["value"]
    marks = {k: p for k, p in made.frame.marks.items() if k.startswith("rail-outside@")}
    assert len(marks) > 10
    for x, y, _ in marks.values():
        assert interpolate(xs, ys, x) + width / 2 == pytest.approx(y, abs=0.6)
    # The bumps are gone, the bend at the front stays.
    assert interpolate(xs, ys, -1500) == pytest.approx(520, abs=5)
    assert ys[-1] == pytest.approx(points[0][1], abs=0.1)
    moved = {a.name: a.value for a in made.inputs["frame"].assumptions}
    assert moved["rail_moved_sideways_by"] == pytest.approx(90, abs=5)


def test_large_change_of_a_blueprint_value_is_a_failed_check():
    data = read("ladder-pickup")
    assert build._change_checks(build.plan(Blueprint.model_validate(data))) == []
    data["dimensions"]["floor_height"]["value"] = 480.0  # Below the top of the frame rails.
    made = build.plan(Blueprint.model_validate(data))
    (found,) = build._change_checks(made)
    assert found["check"] == "blueprint: floor_height used as given"
    assert found["result"] == "fail" and found["expected"] == 480
    assert found["cause"] == "blueprint_contradiction"
    data["dimensions"]["floor_height"]["value"] = 700.0
    (found,) = build._change_checks(build.plan(Blueprint.model_validate(data)))
    assert found["result"] == "pass" and found["measured"] > 700


@pytest.mark.parametrize("width", [1250.0, 1500.0])
def test_hood_edge_has_the_given_width(width):
    data = read("unibody-sedan")
    data["dimensions"]["hood_width"] = {"value": width, "source": "invented", "basis": "proposed"}
    made = build.plan(Blueprint.model_validate(data))
    assert "hood_width" not in {c.name for c in made.inputs["body"].changed}
    edge = made.body.panels["hood_edge"]
    assert 2 * max(p[1] for p in edge) == pytest.approx(width, abs=1)
    x, y, z = edge[-1]
    assert body_shape.skin_z(made.body, x, y) == pytest.approx(z)
    assert any(name.startswith("hood_edge@") for name in build._surface_points(made))


def test_corners_are_found_from_the_bend():
    square = [(0, 0), (50, 0), (100, 0), (100, 50), (100, 100), (50, 100), (0, 100), (0, 50)]
    assert corners(square, closed=True) == [0, 2, 4, 6]
    assert corners(square[:5], closed=False) == [2]
    circle = [(500 * math.cos(a / 20), 500 * math.sin(a / 20)) for a in range(126)]
    assert corners(circle, closed=True) == []
    # A corner drawn with a small radius counts once.
    arc = [(100 + 10 * math.sin(a / 5), 10 - 10 * math.cos(a / 5)) for a in range(9)]
    assert len(corners([(0, 0), (50, 0), *arc, (110, 60), (110, 120)], closed=False)) == 1


def test_firewall_behind_the_front_door_names_both_values():
    data = read("ladder-pickup")
    data["dimensions"]["floor_height"]["value"] = 480
    data["points"]["firewall"]["x"] = -1700.0
    made = build.plan(Blueprint.model_validate(data))
    assert not made.failed
    (found,) = (c for c in made.inputs["body"].changed if c.name == "front_door_rear.x")
    assert found.cause == "blueprint_contradiction" and "firewall" in found.reason
    assert f"{ahead(made) - 1700:.0f}" in found.reason


def test_line_without_a_place_to_measure_is_reported():
    data = read("unibody-sedan")
    counts = {}
    for width in (900.0, 1500.0):
        data["dimensions"]["hood_width"] = {
            "value": width,
            "source": "invented",
            "basis": "proposed",
        }
        made = build.plan(Blueprint.model_validate(data))
        counts[width] = build._unmeasured(made)["hood_edge"]
        measured = sum(n.startswith("hood_edge@") for n in build._surface_points(made))
        assert measured == counts[width]["places"] - counts[width]["not_measured"]
    assert counts[900.0]["not_measured"] == counts[900.0]["places"]  # Below the hood ridge.
    assert counts[1500.0]["not_measured"] < counts[1500.0]["places"]


def traced(change=None):
    data = read("traced-sedan")
    if change:
        change(data["outlines"])
    return build.plan(Blueprint.model_validate(data))


def test_traced_outlines_shape_the_body():
    made = traced()
    body, corners_found = made.body, made.record()["parts"]["body"]["outline_corners"]
    side = [tuple(p) for p in made.placed.outlines["side"].points]
    for x, z in side:
        if body.tail + 100 < x < body.nose - 100 and z > 700:
            assert body.at("centre", x) == pytest.approx((0, z), abs=1.5)
    plan = made.placed.outlines["plan"].points
    for x, y in plan:
        if body.tail + 300 < x < body.nose - 300:
            assert body.traced.plan(x) == pytest.approx(y, abs=1.5)
    # Corners that were found must never read as traced.
    assert corners_found["traced"] == [] and len(corners_found["derived"]) >= 7
    assert body.windshield[0][0] == pytest.approx(ahead(made) - 580, abs=5)
    ids = [s["id"] for s in made.recipes["body"]["steps"]]
    assert {"opening-front-window", "opening-rear-window", "opening-windshield"} <= set(ids)
    assert "windshield-opening" not in ids and "side-opening-1" not in ids
    conflicts = {c["subject"] for c in made.record()["conflicts"]}
    assert {"drawing-length", "drawing-width"} <= conflicts


def test_marked_corners_overrule_the_detection():
    found = traced().body.traced.derived
    points = [tuple(p) for p in traced().placed.outlines["side"].points]
    marks = [points.index(p) for p in found[:7]]
    made = traced(lambda o: o["side"].update(corners=marks))
    assert sorted(made.body.traced.marked) == sorted(found[:7])
    assert set(made.body.traced.derived).isdisjoint(found[:7])


def test_either_direction_gives_the_same_body():
    first = traced()
    second = traced(lambda o: o["side"]["points"].reverse())
    for x in (600.0, -900.0, -3000.0):
        assert second.body.at("roof_rail", x) == pytest.approx(first.body.at("roof_rail", x), abs=1)


@pytest.mark.parametrize("missing", ["plan", "cabin", "hood", "all"])
def test_missing_views_are_assumed_and_listed(missing):
    def drop(outlines):
        for name in ("plan", "cabin", "hood") if missing == "all" else (missing,):
            del outlines[name]

    made = traced(drop)
    assert not made.failed
    names = {a.name for a in made.inputs["body"].assumptions}
    assert ("end_bow" in names) == (missing in ("plan", "all"))
    assert ("section" in names) == (missing == "all")


def test_one_section_through_the_cabin_does_not_bend_the_hood():
    """A deep fall of the roof once pulled the hood edge down until the outline folded."""

    def change(lines):
        lines.pop("hood")
        side = [p for p in lines["cabin"]["points"] if p[1] < 950]
        turns = [math.pi / 40 * i for i in range(21)]
        dome = [[890 * math.cos(t), 955 + 485 * math.sin(t)] for t in turns]
        lines["cabin"]["points"] = [*side, *dome]

    made = traced(change)
    assert "body" in made.recipes, made.record()["left_out"]
    shape = made.body.traced
    (cabin,) = shape.walls
    assert shape.fall(cabin.x, 0.9 * shape.half) > 250
    for x in (shape.nose - 100, 1600, 1000, shape.tail + 300):
        assert shape.fall(x, 0.9 * shape.plan(x)) < 90
    assert "section_between_stations" in {
        a["name"] for a in made.record()["parts"]["body"]["assumptions"]
    }


def test_folded_outline_is_refused_in_plain_words(monkeypatch):
    monkeypatch.setattr(outlines, "CROWN_MM", 900.0)
    made = traced(lambda lines: lines.pop("hood"))
    assert "body" not in made.recipes
    assert "outer surface folds over itself" in str(made.record()["left_out"]["body"])


def test_rising_underside_belongs_to_the_open_underside(car_with_doors):
    made = build.plan(Blueprint.model_validate(car_with_doors))
    assert "body" in made.recipes
    shape = made.body.traced
    # It rises 1 in 5 over 700 mm, far above the share of the height that counted before.
    rear = shape._underside[0][0][0]
    assert shape.bottom(rear) > shape.floor_line + 50
    assert shape.under((rear + 100, shape.bottom(rear + 100)))
    assert not shape.under((rear + 100, shape.top(rear + 100)))
    assert not shape.under((shape.rear(600), 600))
    # It is open in the middle, so there only the outline of the whole body is compared.
    spots = [s for n, s in build._outline_spots(made).items() if n.startswith("outline side")]
    low = [s for s in spots if s.at[2] < 400 and rear + 50 < s.at[0] < 0]
    assert low and {s.along for s in low} == {"y"}


def test_message_names_the_cavity_when_only_that_folds(monkeypatch, car_with_doors):
    real = outlines.crossing
    count = iter(range(100))
    monkeypatch.setattr(
        outlines,
        "crossing",
        lambda *a: (0.0, 0.0) if next(count) >= outlines.SKIN_SLICES else real(*a),
    )
    made = build.plan(Blueprint.model_validate(car_with_doors))
    assert "cavity 30 mm inside the skin folds" in str(made.record()["left_out"]["body"])


def test_hood_and_trunk_sections_leave_the_roof_alone():
    def change(lines):
        low = [[y, 1.08 * z] for y, z in lines["hood"]["points"]]
        lines["trunk"] = lines["hood"] | {"x": -3400.0, "points": low}

    shape = traced(change).body.traced
    assert len(shape.walls) == 3
    inside = [x for x in range(-1300, 600, 100) if shape.top(x) > 1250]
    assert len(inside) > 8
    for z in (1050, 1150, 1250):
        widths = [shape.width(x, z) for x in inside]
        assert max(widths) - min(widths) < 10
    # Below the belt the width still follows the plan outline, between the sections.
    assert shape.width(1900, 600) < shape.width(-300, 600) - 30


def test_underside_between_points_far_apart_is_straight_and_named():
    def names(made):
        found = made.record()["parts"]["body"]["assumptions"]
        return [a for a in found if a["name"] == "underside_straight"]

    def change(lines):
        # A person traced nothing of the underside and marked only two corners.
        points = [p for p in lines["side"]["points"] if p[1] > 230]
        marks = [min(points, key=lambda p: math.dist(p, c)) for c in ([-3300, 903], [-640, 990])]
        lines["side"] |= {"points": points, "corners": sorted(map(points.index, marks))}

    assert names(traced()) == []
    made = traced(change)
    (found,) = names(made)
    assert found["value"] > outlines.SAG_MM and "straight there" in found["reason"]
    assert made.body.traced.low == pytest.approx(145, abs=0.1)


def test_doors_down_to_the_sill_are_not_measured_as_skin(car_with_doors):
    made = build.plan(Blueprint.model_validate(car_with_doors))
    request, _ = build._request(made, Path("unused"))
    rings = [c for c in made.body.cuts if c.view == "side"]
    assert len(rings) == 3
    for name, spot in request["skin"].items():
        if not spot["along"]:
            assert not any(c.near(spot["at"], 10) for c in rings), name
    counts = build._unmeasured(made)
    # The doors take the sides of the cabin section. Its roof is still measured, across the car.
    cabin = [s for n, s in build._outline_spots(made).items() if n.startswith("outline cabin@")]
    kept = [s.at for s in cabin if not s.why]
    gone = len(cabin) - len(kept)
    assert counts["outline cabin"] == {"places": len(cabin), "not_measured": gone, "opening": gone}
    assert len(kept) >= 20 and min(at[2] for at in kept[1:]) > 1300 and kept[-1][1] == 0
    assert kept[0][2] < 230  # On the sill below the door.
    # The skin beside the doors and arches shows the width, so no place of the plan is left out.
    assert "outline plan" not in counts


def test_outline_without_places_does_not_read_as_passed(monkeypatch, car_with_doors):
    made = build.plan(Blueprint.model_validate(car_with_doors))
    # The roof of the cabin section away as well.
    spots = build._outline_spots(made)
    for name in [n for n in spots if n.startswith("outline cabin@")]:
        spots[name] = replace(spots[name], why="opening")
    monkeypatch.setattr(build, "_outline_spots", lambda made: spots)
    request, controls = build._request(made, Path("unused"))
    # As if every place were met exactly.
    found = {"heights": {}, "walls": {"nose@0": 30.0}, "depths": {}, "pairs": {}}
    request["walls"] = {"nose@0": [[2300, 0, 300], [1, 0, 0]]}
    found["points"] = {n: 99.0 if n.startswith("opening") else 0.0 for n in request["points"]}
    found["skin"] = dict.fromkeys(request["skin"], 0.0)
    checks = {c["check"]: c for c in build._fit_checks(made, found, request, controls)}
    assert checks["body: distance to the cabin outline"]["result"] == "not_measured"
    assert "body: distance to the cabin outline, largest" not in checks
    plan = checks["body: distance to the plan outline, largest"]
    assert plan["places"] == plan["places_measured"] == 92
    # Beside doors and arches the drawn width itself is cut away. The line says how often.
    assert 20 < plan["places_beside_openings"] < 92
    side = checks["body: distance to the side outline, largest"]
    assert 0.8 * side["places"] < side["places_measured"] < side["places"]
    assert 0 < side["places_beside_openings"] < side["places_measured"]
    assert checks["body: distance to the plan outline, average"]["result"] == "pass"
    assert {c["result"] for c in checks.values()} == {"pass", "not_measured"}


def test_view_with_another_height_is_a_conflict_and_the_written_one_is_built(car_with_doors):
    lines = car_with_doors["outlines"]
    lines["side"]["points"] = [
        [x, z if z < 1000 else z - 15 * (z - 1000) / 440] for x, z in lines["side"]["points"]
    ]
    made = build.plan(Blueprint.model_validate(car_with_doors))
    found = {c["subject"]: c["detail"] for c in made.record()["conflicts"]}
    assert "1425.0 mm in the side outline" in found["drawing-height"]
    assert "1440.0 mm in side-view" in found["drawing-height"]
    assert "the side outline is used" in found["section-cabin-side"]
    body = {"minimum_mm": [-2455, -905, 145], "maximum_mm": [2325, 905, 1440], "mirror_mm": 0}
    checks = build._size_checks(made.placed, {"body": body})
    assert {"body: height", "body: length", "body: body_width"} <= {c["check"] for c in checks}
    assert [c for c in checks if c["result"] != "pass"] == []
    low = {"body": body | {"maximum_mm": [2325, 905, 1425]}}
    failed = [c["check"] for c in build._size_checks(made.placed, low) if c["result"] == "fail"]
    assert failed == ["body: height"]
    # The roof is compared where the moved side outline puts it.
    top = max(s.at[2] for n, s in build._outline_spots(made).items() if "cabin" in n and not s.why)
    assert top == pytest.approx(1440, abs=1)


def test_roof_follows_the_section_and_not_a_plain_curve(car_with_doors):
    made = build.plan(Blueprint.model_validate(car_with_doors))
    shape = made.body.traced
    spots = [s for n, s in build._outline_spots(made).items() if "cabin" in n and not s.why]
    places = [s.at for s in spots if s.at[2] > 1300]
    assert max(abs(shape.upper(x, y) - z) for x, y, z in places) < 3


def test_windows_across_the_centre_are_made_even(car_with_doors):
    def even(data):
        made = build.plan(Blueprint.model_validate(data))
        return made, [c.ring for c in made.body.cuts if c.view == "front"]

    made, rings = even(car_with_doors)
    assert len(rings) == 2
    for ring in rings:
        assert {(-y, z) for y, z in ring} == set(ring) | {(-0.0, z) for y, z in ring if y == 0}
    assert made.body.uneven["opening-windshield"] == pytest.approx(7, abs=0.5)
    assert made.body.uneven["opening-windshield"] < build.UNEVEN_MM
    car_with_doors["outlines"]["windshield"]["points"][1][0] += 30
    assert even(car_with_doors)[0].body.uneven["opening-windshield"] > build.UNEVEN_MM


@pytest.mark.parametrize("front", [False, True])
def test_sides_follow_the_drawings_between_the_drawn_sections(front, car_with_doors):
    for data in (read("traced-sedan"), car_with_doors):
        if front:
            seen = {k: v for k, v in data["outlines"]["cabin"].items() if k != "x"}
            data["outlines"]["ahead"] = seen | {"use": "silhouette", "view": "front"}
        shape = build.plan(Blueprint.model_validate(data)).body.traced
        off = {
            (round(x), z): shape.width(x, z) - shape.wanted(x, z)
            for x in shape.xs[2:-2]
            for z in range(int(shape.bottom(x)) + 20, int(shape.top(x)) - 20, 10)
        }
        far = {place: by for place, by in off.items() if abs(by) > 6}
        # Known: at the foot of the rear window the shoulder of the trunk bends between two of the
        # heights of the loft, which is up to 6.4 mm wider than the drawings there. It read as
        # 5.4 mm while the whole body was built 1.6 mm narrower than written.
        assert all(x == -1725 and 880 < z < 910 and by < 6.5 for (x, z), by in far.items()), far
        assert len(far) <= 3


def test_cavity_has_the_stations_of_the_skin(open_car):
    """With fewer, the wall was half as thick as it should be where the plan outline bends."""
    made = build.plan(Blueprint.model_validate(open_car))
    lofts = {s["id"]: s["sections"] for s in made.recipes["body"]["steps"] if s["op"] == "loft"}
    skin, room = (
        [s["placement"]["translation_mm"][0] for s in lofts[name]]
        for name in ("skin-width", "room-width")
    )
    assert room == pytest.approx(skin)


def test_width_between_the_sections_is_measured_on_the_finished_body():
    made = traced()
    name = "outline planned width@"
    spots = {n: s for n, s in build._outline_spots(made).items() if n.startswith(name)}
    assert len(spots) > 60
    assert {round(s.at[0]) for s in spots.values()}.isdisjoint(w.x for w in made.body.traced.walls)
    for spot in spots.values():
        x, y, z = spot.at
        # Beside the nose the loft cuts the rounded corner by up to 7.2 mm. The finished body may be
        # 10 mm off.
        assert made.body.traced.width(x, z) == pytest.approx(y, abs=7.5)
        assert math.hypot(*spot.out) == pytest.approx(1)


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("inner", [(0, 0), (6, 6), (-6, -6), (-9, 4)])
def test_left_half_of_a_window_is_one_opening(inner, side, car_with_doors):
    line = car_with_doors["outlines"]["windshield"]
    points = [[inner[0], 960], [560, 960], [500, 1330], [inner[1], 1330]]
    line["points"] = [[side * y, z] for y, z in points]
    made = build.plan(Blueprint.model_validate(car_with_doors))
    (ring,) = (c.ring for c in made.body.cuts if c.name == "opening-windshield")
    assert min(y for y, _ in ring) == -max(y for y, _ in ring) == pytest.approx(-560, abs=5)
    assert "opening-windshield-right" not in {s["id"] for s in made.recipes["body"]["steps"]}


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("inner", [0, 6, -6])
def test_left_half_seen_from_above_is_one_opening(inner, side, car_with_doors):
    lines = car_with_doors["outlines"]
    points = [[700, inner], [700, 300], [400, 300], [400, inner]]
    lines["hatch"] = lines["windshield"] | {
        "view": "plan",
        "drawing": lines["plan"]["drawing"],
        "points": [[x, side * y] for x, y in points],
    }
    made = build.plan(Blueprint.model_validate(car_with_doors))
    (ring,) = (c.ring for c in made.body.cuts if c.name == "opening-hatch")
    assert min(y for _, y in ring) == -max(y for _, y in ring) == pytest.approx(-300, abs=5)


@pytest.mark.parametrize(
    "inner, code, amount",
    [
        ((0, 0), None, 0),
        ((-6, -6), "opening_half", 6),
        ((4, 0), "opening_half", 4),
        ((-12, -12), "opening_uneven", 548),
        ((-6, 14), "opening_uneven", 554),
    ],
)
@pytest.mark.parametrize("side", [1, -1])
def test_opening_taken_as_a_half_or_evened_is_listed(side, inner, code, amount, car_with_doors):
    line = car_with_doors["outlines"]["windshield"]
    points = [[inner[0], 960], [560, 960], [500, 1330], [inner[1], 1330]]
    line["points"] = [[side * y, z] for y, z in points]
    made = build.plan(Blueprint.model_validate(car_with_doors))
    found = [c for c in concerns(made) if c["id"] == "sides-opening-windshield"]
    assert [c["code"] for c in found] == ([code] if code else [])
    for c in found:
        VehicleConcern.model_validate(c)
        assert c["value"]["amount"] == pytest.approx(amount, abs=12)


def test_half_window_far_past_the_middle_is_as_wide_on_both_sides(car_with_doors):
    wide = []
    for side in (1, -1):
        points = [[side * y, z] for y, z in ((-12, 960), (560, 960), (500, 1330), (-12, 1330))]
        car_with_doors["outlines"]["windshield"]["points"] = points
        made = build.plan(Blueprint.model_validate(car_with_doors))
        [cut] = [c for c in made.body.cuts if c.name == "opening-windshield"]
        wide.append(max(y for y, _ in cut.ring) - min(y for y, _ in cut.ring))
        [found] = [c for c in concerns(made) if c["id"] == "sides-opening-windshield"]
        assert f"{wide[-1]:.0f} mm wide" in found["assumed"]
    assert wide[0] == pytest.approx(572, abs=2) and wide[1] == pytest.approx(wide[0], abs=0.1)


@pytest.mark.parametrize("low, high", [(-6, 6), (-8, 20)])
def test_small_opening_in_the_middle_is_not_a_half(low, high):
    assert outlines._both_halves([(low, 0), (high, 0), (high, 30), (low, 30)]) is None


def with_window_from_above(data, wider=0.0, longer=(0.0, 0.0)):
    """The windshield a second time, as seen from above; `longer` at its foot and its head."""
    lines = data["outlines"]
    before = build.plan(Blueprint.model_validate(data))
    traced, (foot, head) = before.body.traced, sorted(p[0] for p in before.body.windshield)
    (ring,) = (c.ring for c in before.body.cuts if c.name == "opening-windshield")
    seen = []
    for y, z in outlines._dense(ring):
        if y >= 0:
            spots = [foot + (head - foot) * i / 400 for i in range(401)]
            x = min(spots, key=lambda x: abs(traced.upper(x, y) - z))
            x += longer[0] if z < 1100 else -longer[1]
            seen.append([x - before.placed.size("wheelbase") / 2, y + wider])
    seen += [[x, -y] for x, y in reversed(seen[1:-1])]
    lines["glass-above"] = lines["windshield"] | {"view": "plan", "points": seen}
    lines["glass-above"]["drawing"] = lines["plan"]["drawing"]
    return before


@pytest.mark.parametrize(
    "wider, longer, off",
    [(0, (0, 0), 0), (60, (0, 0), 60), (0, (-100, 0), 100), (0, (0, -100), 100)],
)
def test_window_drawn_in_two_views_is_cut_once_as_seen_from_the_front(
    wider, longer, off, car_with_doors
):
    before = with_window_from_above(car_with_doors, wider, longer)
    made = build.plan(Blueprint.model_validate(car_with_doors))
    assert [c.ring for c in made.body.cuts] == [c.ring for c in before.body.cuts]
    found, _ = made.body.apart["opening-glass-above"]
    assert found == pytest.approx(off, abs=9)
    listed = [c for c in concerns(made) if c["id"] == "views-opening-glass-above"]
    assert len(listed) == (off > 0)
    names = {a["name"] for a in made.record()["parts"]["body"]["assumptions"]}
    assert "opening-glass-above_same_as" in names


@pytest.mark.parametrize("beside", [False, True])
def test_small_hole_or_a_line_off_the_body_is_not_the_window_from_above(beside, car_with_doors):
    with_window_from_above(car_with_doors)
    line = car_with_doors["outlines"]["windshield"]
    y, z = (1500, 1100) if beside else (0, 1250)
    line["points"] = [[y + a, z + b] for a, b in ((-60, -30), (60, -30), (60, 30), (-60, 30))]
    made = build.plan(Blueprint.model_validate(car_with_doors))
    assert "opening-glass-above" in {c.name for c in made.body.cuts}
    assert not made.body.apart


def test_low_rear_window_leaves_the_trunk_whole(car_with_doors):
    made = build.plan(Blueprint.model_validate(car_with_doors))
    (cut,) = (c for c in made.body.cuts if c.view == "front" and c.front < 0)
    foot = made.body.backlight[0][0]
    assert foot - 30 < cut.rear < foot + 30
    assert min(z for _, z in cut.ring) >= made.body.traced.top(cut.rear)
    names = {a["name"] for a in made.record()["parts"]["body"]["assumptions"]}
    assert "opening-backlight_hidden" in names


def test_missing_windshield_pillar_is_found(car_with_doors):
    def pillar(data):
        made = build.plan(Blueprint.model_validate(data))
        checks = build._strip_checks(made)
        (found,) = (c for c in checks if "pillar beside the windshield" in c["check"])
        return found, made

    assert pillar(car_with_doors)[0]["result"] == "pass"
    door = car_with_doors["outlines"]["front-door"]["points"]
    door[1:5] = [[-575, 900], [-860, 1230], [-1290, 1310]]
    found, made = pillar(car_with_doors)
    assert found["result"] == "fail"
    # The check has the place of the pillar, so the concern does not point at the whole car.
    x, y, z = found["at"]
    (foot, low), (head, high) = made.body.windshield
    assert min(foot, head) - 400 < x < max(foot, head) and low < z < high and 500 < y < 905
    [concern] = [c for c in concerns(made, [found]) if "pillar" in c["title"].lower()]
    assert concern["box_mm"] == [x, y, z, x, y, z]


def test_windshield_pillar_is_looked_at_when_only_the_side_window_is_traced():
    """An assumed windshield counts as well, and a pillar that was not found is no pass."""

    def pillar(data):
        made = build.plan(Blueprint.model_validate(data))
        (found,) = (c for c in build._strip_checks(made) if "beside the windshield" in c["check"])
        return found["result"]

    data = read("traced-sedan")
    del data["outlines"]["windshield"]
    assert pillar(data) == "pass"
    window = data["outlines"]["front-window"]
    window["points"] = [[x + 400 if x > -1100 else x, z] for x, z in window["points"]]
    assert pillar(data) == "fail"


@pytest.mark.parametrize("rounded", [False, True])
def test_ends_follow_the_plan_outline_round_the_corners(rounded, car_with_doors):
    data = car_with_doors if rounded else read("traced-sedan")
    made = build.plan(Blueprint.model_validate(data))
    shape = made.body.traced
    (line,) = made.placed.traced("silhouette", "plan").values()

    def inside(x, y):
        ends = [
            f(shape.moved(px, pz, y)[0] for px, pz in shape.ring if pz > shape.low + 300)
            for f in (min, max)
        ]
        # Above the hood or trunk there is no body whose width could be seen.
        wide = max(shape.width(x, z) for z in shape.heights if z < shape.top(x))
        return ends[0] <= x <= ends[1] and y <= wide

    points = list(line.points)
    middle = (shape.nose + shape.tail) / 2
    for a, (x, y), b in zip(points, points[1:], points[2:], strict=False):
        if min(shape.nose - x, x - shape.tail) > 450:
            continue
        across, along = abs(a[0] - b[0]), abs(a[1] - b[1])
        size = math.hypot(across, along)
        out = math.copysign(along / size, x - middle), across / size
        assert inside(x - 7 * out[0], y - 7 * out[1]), (x, y)
        assert not inside(x + 7 * out[0], y + 7 * out[1]), (x, y)


def test_underside_stays_on_the_side_outline_beside_the_centre(car_with_doors):
    shape = build.plan(Blueprint.model_validate(car_with_doors)).body.traced
    places = [p for p in shape.ring if shape._flat(p) and p[0] < shape.tail + 700]
    assert len(places) > 5
    for y in (300, 600, 800):
        for x, z in (shape.moved(*p, y) for p in places):
            assert z == pytest.approx(shape.bottom(x), abs=1)


def test_bulkhead_leaves_room_for_the_front_wheels():
    """The notch is measured from the front axle, which does not lie at the origin."""
    made = build.plan(Blueprint.model_validate(read("unibody-van")))
    wheel = build._tyres(made)["tyre-front-left"]
    (step,) = (s for s in made.recipes["frame"]["steps"] if s["id"] == "bulkhead")
    (x, _, _), (at, middle, height) = made.frame.marks["firewall front"], wheel["centre"]
    assert abs(x - at) < wheel["radius"]
    outline, inner = step["profile"]["points"], middle - wheel["width"] / 2
    for (y0, z0), (y1, z1) in zip(outline, outline[1:] + outline[:1], strict=True):
        for t in range(21):
            y, z = y0 + (y1 - y0) * t / 20, z0 + (z1 - z0) * t / 20
            assert abs(y) < inner or math.hypot(x - at, z - height) > wheel["radius"], (y, z)


def test_point_on_the_centre_plane_is_not_doubled():
    ring = [(0.0, 900.0), (600.0, 905.0), (550.0, 1300.0), (0.4, 1310.0), (-551.0, 1301.0)]
    even = outlines.symmetric([*ring, (-600.0, 904.0)])
    pairs = zip(even, even[1:] + even[:1], strict=True)
    assert min(math.dist(a, b) for a, b in pairs) > 100
    assert {round(-y, 6) + 0.0 for y, _ in even} == {round(y, 6) + 0.0 for y, _ in even}
    assert sum(y == 0 for y, _ in even) == 2


def test_side_and_plan_need_enough_measured_places(car_with_doors, monkeypatch):
    made = build.plan(Blueprint.model_validate(car_with_doors))
    counts = {"places": 100, "not_measured": 51, "opening": 51}
    for name, enough in (("plan", False), ("side", False), ("hood", True)):
        assert build._measured_share({f"outline {name}": counts}, name) == (49, 100, enough)
    spots = build._outline_spots(made)
    for name in [n for n in spots if n.startswith("outline plan@")][:60]:
        spots[name] = replace(spots[name], why="opening")
    monkeypatch.setattr(build, "_outline_spots", lambda made: spots)
    # So the vehicle is incomplete, while a section with few places left is only named.
    assert list(build._missing_checks(build._unmeasured(made))) == ["check: outline plan"]


def test_rear_window_and_trunk_are_one_opening(open_car):
    made = build.plan(Blueprint.model_validate(open_car))
    names = {s["id"] for s in made.recipes["body"]["steps"]}
    assert {
        "opening-rear-bay",
        "opening-engine-bay",
        "opening-grille",
        "opening-lamp-right",
    } <= names
    # Neither the traced rear window nor an assumed one is cut as well.
    assert not names & {"opening-backlight", "backlight-opening"}
    body = made.record()["parts"]["body"]
    assert body["closed_over"] == []
    (found,) = (a for a in body["assumptions"] if a["name"] == "opening-backlight_part_of")
    assert 0 < found["value"] < 150
    checks = {c["check"]: c for c in build._strip_checks(made)}
    assert {c["result"] for c in checks.values()} == {"pass"}
    assert any("pillar beside the backlight" in name for name in checks)
    assert any("rim around opening-rear-bay" in name for name in checks)
    assert not build._missing_checks(
        {n: c for n, c in build._unmeasured(made).items() if not build._cut_away(made, n)}
    )


@pytest.mark.parametrize("name", NAMES)
def test_bodies_without_outlines_have_their_pillars_checked(name):
    checks = build._strip_checks(build.plan(Blueprint.model_validate(read(name))))
    assert any("pillar beside the windshield" in c["check"] for c in checks)
    assert {c["result"] for c in checks} == {"pass"}


def test_opening_drawn_on_the_right_side_is_mirrored(car_with_doors):
    kept = {k: v for k, v in car_with_doors["outlines"]["windshield"].items() if k != "drawing"}
    left = {
        "vent": ("plan", [[300, 200], [300, 500], [500, 480], [500, 220]]),
        "lamp": ("front", [[540, 480], [680, 480], [670, 590], [540, 590]]),
    }
    found = []
    for sign in (1, -1):
        for name, (view, points) in left.items():
            points = [[a, sign * b] if view == "plan" else [sign * a, b] for a, b in points]
            car_with_doors["outlines"][name] = kept | {"view": view, "points": points}
        made = build.plan(Blueprint.model_validate(car_with_doors))
        cuts = [c for c in made.body.cuts if c.name in ("opening-vent", "opening-lamp")]
        found.append([(c.name, c.low, {(p[0], p[1]) for p in c.ring}) for c in cuts])
    assert len(found[0]) == 4 and found[0] == found[1]


def test_deep_opening_does_not_cut_through_a_nose_that_draws_in_below(open_car):
    open_car["outlines"]["engine-bay"]["depth"] = 550
    side = open_car["outlines"]["side"]
    side["points"] = [
        [min(x, 560 + 1.25 * (z - 145)) if x > 500 and z < 440 else x, z] for x, z in side["points"]
    ]
    made = build.plan(Blueprint.model_validate(open_car))
    [changed] = [c for c in made.inputs["body"].changed if c.name == "opening-engine-bay_depth"]
    assert changed.given == 550 and 350 < changed.used < 440
    checks = {c["check"]: c for c in build._strip_checks(made)}
    [rim] = [c for n, c in checks.items() if n.startswith("body: rim around opening-engine-bay")]
    assert rim["result"] == "pass" and rim["measured"] >= 30
    assert not [c for c in build._change_checks(made) if "engine-bay" in c["check"]]
    line = checks["body: opening-engine-bay is cut less deep than the drawing asks"]
    assert (line["asked"], line["used"]) == (550, changed.used)
    # The rear window lies in the opening from above, which has a line of its own.
    joined = checks["body: opening-rear-bay and opening-backlight are one opening"]
    assert joined["joined"] and 0 < joined["largest_sideways_distance"] < 100


def test_opening_from_above_stops_at_its_depth(open_car):
    made = build.plan(Blueprint.model_validate(open_car))
    cuts = {c.name: c for c in made.body.cuts}
    bay, rear = cuts["opening-engine-bay"], cuts["opening-rear-bay"]
    edge = min(made.body.traced.upper(x, abs(y)) for x, y in bay.ring)
    assert edge - 460 < bay.low < edge - 440
    assert rear.near((-2000, 0, rear.low + 1), 0) and not rear.near((-2000, 0, rear.low - 1), 0)
    # Floor and housings come after the cut, so it cannot reach them.
    order = [s["id"] for s in made.recipes["body"]["steps"]]
    assert order.index("open-shell") < order.index("lined")


def test_hood_and_trunk_without_an_opening_are_named(car_with_doors):
    made = build.plan(Blueprint.model_validate(car_with_doors))
    assert made.record()["parts"]["body"]["closed_over"] == ["hood", "trunk"]


@pytest.mark.parametrize(
    "points, joined",
    [
        ([[-560, 420], [560, 420], [560, 820], [-560, 820]], True),
        ([[-90, 420], [90, 420], [90, 820], [-90, 820]], False),
        ([[-560, 420], [560, 420], [560, 640], [-560, 640]], False),
        # A strip of lamps, less high than the skin above it.
        ([[-640, 700], [640, 700], [640, 740], [-640, 740]], False),
        # Wide below, narrow above: the skin beside its upper edge stays, and so does the bar.
        ([[-600, 420], [600, 420], [300, 820], [-300, 820]], False),
        # An edge that falls towards the sides, with more than 250 mm of skin above it there.
        ([[-300, 420], [300, 420], [600, 600], [300, 820], [-300, 820], [-600, 600]], False),
    ],
)
def test_trunk_is_open_down_to_the_rear_sill(points, joined, car_with_trunk_open):
    data = car_with_trunk_open
    data["outlines"]["rear-panel"]["points"] = points
    made = build.plan(Blueprint.model_validate(data))
    steps_made = {s["id"] for s in made.recipes["body"]["steps"]}
    assert ("opening-rear-panel-up" in steps_made) == joined
    traced = made.body.traced
    middle = (traced.tail + 30, 0, traced.top(traced.tail + 30) - 20)
    assert any(c.near(middle, 0) for c in made.body.cuts) == joined
    checks = {c["check"]: c for c in build._strip_checks(made)}
    assert {c["result"] for c in checks.values()} == {"pass"}, checks
    listed = [c for c in concerns(made) if c["id"] == "bar-opening-rear-panel"]
    # The rear edge of the trunk is bowed; nothing of the bar stays beside the middle either.
    for y in range(0, 550, 25) if joined else ():
        for x in range(int(traced.tail + traced.setbacks[1](y)) + 5, int(traced.tail) + 400, 5):
            place = (x, y, traced.upper(x, y) - 3)
            assert place[2] < 815 or any(c.near(place, 0) for c in made.body.cuts), place
    assert len(listed) == joined
    for c in listed:
        assert "was left out" in c["title"] and 50 < c["value"]["amount"] < 250


@pytest.mark.parametrize("top", [450, 560])
def test_bar_is_taken_away_only_above_the_upper_edge(top, car_with_trunk_open):
    data = car_with_trunk_open
    points = [[-620, 420], [620, 420], [620, 520], [top, 820], [-top, 820], [-620, 520]]
    data["outlines"]["rear-panel"]["points"] = points
    made = build.plan(Blueprint.model_validate(data))
    (bar,) = (c for c in made.body.cuts if max(z for _, z in c.ring) > 1500)
    assert max(y for y, _ in bar.ring) == pytest.approx(top, abs=6)
    assert min(z for _, z in bar.ring) == pytest.approx(815, abs=6)
    # The skin beside the narrow upper part stays, as it is drawn.
    x = made.body.traced.tail + 30
    assert not any(c.near((x, 600, 780), 0) for c in made.body.cuts)


def test_opening_into_the_windshield_is_reported(open_car):
    bay = open_car["outlines"]["engine-bay"]
    bay["points"] = [[-900 if x == -480 else x, y] for x, y in bay["points"]]
    checks = build._strip_checks(build.plan(Blueprint.model_validate(open_car)))
    (found,) = (c for c in checks if "engine-bay and opening-windshield" in c["check"])
    assert found["result"] == "fail"


def test_opening_in_the_tail_does_not_add_a_rear_window(car_with_doors):
    lines = car_with_doors["outlines"]
    lines["rear-panel"] = lines["backlight"] | {
        "points": [[-420, 480], [420, 480], [420, 640], [-420, 640]]
    }
    made = build.plan(Blueprint.model_validate(car_with_doors))
    names = {s["id"] for s in made.recipes["body"]["steps"]}
    assert "opening-backlight" in names and "backlight-opening" not in names


def test_rounded_nose_does_not_pull_the_hood_along(car_with_doors):
    """Behind the corner the hood keeps the height that its section shows."""
    shape = build.plan(Blueprint.model_validate(car_with_doors)).body.traced
    for x in (1500, 1600, 1695):
        for y in (300, 600, 750):
            assert shape.upper(x, y) == pytest.approx(shape.top(x) - shape.fall(x, y), abs=3)


def test_sections_share_the_places_of_their_points():
    """Points at other shares of each section make the kernel's surface twenty times larger."""
    made = {s["id"]: s for s in traced().recipes["body"]["steps"]}
    for name in ("skin-width", "room-width"):
        found = []
        for section in made[name]["sections"]:
            profile = section["profile"]
            side = profile["segments"][0]
            line, at = [profile["start"], *side["through"], side["to"]], [0.0]
            for a, b in zip(line, line[1:], strict=False):
                at.append(at[-1] + math.dist(a, b))
            found.append([v / at[-1] for v in at])
        assert len(found) > 12
        for shares in found:
            assert shares == pytest.approx(found[0], abs=5e-10)


@pytest.mark.parametrize("rising", [False, True])
def test_cavity_stays_inside_the_skin_below_the_bumpers(rising, car_with_doors):
    made = build.plan(Blueprint.model_validate(car_with_doors)) if rising else traced()
    outline = made.body.traced
    steps = {s["id"]: s for s in made.recipes["body"]["steps"]}

    def middle(name):
        """Side section on the centre plane, as close-set points (x, z)."""
        (section,) = (
            s for s in steps[name]["sections"] if s["placement"]["translation_mm"][1] == 0
        )
        profile, line = section["profile"], []
        at = profile["start"]
        for piece in profile["segments"]:
            points = [at, *piece.get("through", []), piece["to"]]
            line += chords(points) if len(points) > 2 else points
            at = piece["to"]
        return [(x, -z) for x, z in line]

    def ends(line, z):
        found = [
            a[0] + (b[0] - a[0]) * (z - a[1]) / (b[1] - a[1])
            for a, b in zip(line, line[1:], strict=False)
            if (a[1] - z) * (b[1] - z) < 0
        ]
        return min(found), max(found)

    skin, room = middle("skin-side"), middle("room-side")
    # Below these heights the outline is the open underside.
    levels = [end[1] for end, _ in outline._underside]
    for z in range(round(max(outline.floor_line, *levels)) + 40, 700, 30):
        (rear, front), (inner_rear, inner_front) = ends(skin, z), ends(room, z)
        assert front - inner_front > 20 and inner_rear - rear > 20, z
    # The cavity comes out below the body, not through nose or tail.
    bottom = min(z for _, z in room)
    (rear, front), (tail, nose) = ends(room, bottom + 5), (outline.tail, outline.nose)
    assert tail + 60 < rear and front < nose - 60


def world(recipe):
    """Every point that a recipe places, in the vehicle's axes."""
    found = []

    def place(profile, placement):
        x, y, z, w = placement["rotation_xyzw"]
        dx, dy, dz = placement["translation_mm"]
        points = profile.get("points") or [profile.get("center", (0, 0))]
        if profile["kind"] == "curve":
            points = [profile["start"]]
            for piece in profile["segments"]:
                inner = piece.get("through", [])
                points += [inner] if piece["kind"] == "arc" else inner
                points.append(piece["to"])
        for a, b in points:
            found.append(
                (
                    (1 - 2 * (y * y + z * z)) * a + 2 * (x * y - z * w) * b + dx,
                    2 * (x * y + z * w) * a + (1 - 2 * (x * x + z * z)) * b + dy,
                    2 * (x * z - y * w) * a + 2 * (y * z + x * w) * b + dz,
                )
            )

    for step in recipe["steps"]:
        for item in step.get("sections", [step]):
            if "profile" in item:
                place(item["profile"], item["placement"])
    return found


def with_wheelbase(name, wheelbase):
    """A fixture whose rear axle, and all that lies behind it, has moved."""
    data = read(name)
    longer = wheelbase - data["dimensions"]["wheelbase"]["value"]
    data["dimensions"]["wheelbase"]["value"] = wheelbase
    data["dimensions"]["length"]["value"] += longer
    points = data["points"].values()
    lines = [data["rail_path"]] if data.get("rail_path") else []
    middle = -data["dimensions"]["wheelbase"]["value"] * 0.6
    for point in points:
        if point["x"] is not None and point["x"] < middle:
            point["x"] -= longer
    for line in lines:
        line["points"] = [[x - longer if x < middle else x, *rest] for x, *rest in line["points"]]
    return data


@pytest.mark.parametrize("wheelbase", [2350, 3710])
@pytest.mark.parametrize("name", NAMES)
def test_axles_lie_half_the_wheelbase_from_the_origin(name, wheelbase):
    made = build.plan(Blueprint.model_validate(with_wheelbase(name, wheelbase)))
    assert not made.failed
    tyres = build._tyres(made)
    assert {t["centre"][0] for k, t in tyres.items() if "front" in k} == {wheelbase / 2}
    assert {t["centre"][0] for k, t in tyres.items() if "rear" in k} == {-wheelbase / 2}
    arches = {
        round(s["placement"]["translation_mm"][0], 3)
        for s in made.recipes["body"]["steps"]
        if s["id"].startswith("arch-")
    }
    assert arches == {wheelbase / 2, -wheelbase / 2}
    size = made.blueprint.size
    assert made.body.nose == wheelbase / 2 + size("front_overhang")
    assert made.body.tail == -wheelbase / 2 - size("rear_overhang")


@pytest.mark.parametrize("name", [*NAMES, "traced-sedan"])
def test_no_place_in_the_generators_expects_an_axle_at_zero(name, monkeypatch):
    """Move the axles and the blueprint by one metre: everything that is made must follow."""
    original = load_blueprint(FIXTURES / f"invented-{name}.json")
    here = build.plan(original)
    surface = build._surface_points(here)
    axles = Inputs.axles
    monkeypatch.setattr(Inputs, "axles", lambda *a: tuple(x + 1000 for x in axles(*a)))
    monkeypatch.setattr(build, "placed", lambda bp: _shifted(bp, bp.size("wheelbase") / 2 + 1000))
    there = build.plan(original)
    for part in ("frame", "body"):
        first, second = world(here.recipes[part]), world(there.recipes[part])
        assert len(first) == len(second)
        for a, b in zip(first, second, strict=True):
            assert b == pytest.approx((a[0] + 1000, a[1], a[2]), abs=1e-3)
    marks = here.frame.marks
    assert len(marks) == len(there.frame.marks)
    for (x, y, z), at in zip(marks.values(), there.frame.marks.values(), strict=True):
        assert at == pytest.approx((x + 1000, y, z), abs=1e-3)
    first, second = surface, build._surface_points(there)
    assert len(first) == len(second)
    for a, b in zip(first.values(), second.values(), strict=True):
        assert b["at"] == pytest.approx([a["at"][0] + 1000, *a["at"][1:]], abs=1e-3)


def test_blueprint_is_placed_once_and_only_with_a_wheelbase():
    blueprint = load_blueprint(FIXTURES / "invented-ladder-pickup.json")
    with pytest.raises(TypeError, match="already"):
        placed(placed(blueprint))
    with pytest.raises(TypeError, match="project frame"):
        Inputs(blueprint)
    made = build.plan(without(read("ladder-pickup"), "wheelbase"))
    assert made.recipes == {} and made.failed == {"frame": ["wheelbase"], "body": ["wheelbase"]}


def test_least_distance_between_two_openings():
    square = [(0, 0), (100, 0), (100, 100), (0, 100)]

    def moved(dx, dy, size=1.0):
        return [(x * size + dx, y * size + dy) for x, y in square]

    assert apart(square, moved(130, 0)) == pytest.approx(30)
    assert apart(square, moved(130, 140)) == pytest.approx(50)
    assert apart(square, moved(25, 25, 0.5)) == 0  # One inside the other.
    assert apart(square, [(-50, 40), (150, 40), (150, 60), (-50, 60)]) == 0  # A cross.


def test_missing_and_thin_walls_are_reported():
    rays = {"nose@0, 300": [[2200, 0, 300], [1, 0, 0]], "shoulder-1@0": [[0, 900, 700], [0, 1, 0]]}
    good = build._wall_check({"nose@0, 300": 31.0, "shoulder-1@0": 28.0}, rays)
    assert good["result"] == "pass" and good["measured"] == 28.0
    thin = build._wall_check({"nose@0, 300": 12.0, "shoulder-1@0": 28.0}, rays)
    assert thin["result"] == "fail" and "nose@0, 300" in thin["check"]
    assert thin["at"] == [2200, 0, 300]
    gone = build._wall_check({"nose@0, 300": None, "shoulder-1@0": 28.0}, rays)
    assert gone["result"] == "fail" and gone["measured"] == 0


def test_windows_that_almost_meet_are_reported():
    assert {c["result"] for c in build._strip_checks(traced())} == {"pass"}

    def closer(outlines):
        points = outlines["rear-window"]["points"]
        move = apart(points, outlines["front-window"]["points"]) - 8
        outlines["rear-window"]["points"] = [[x + move, z] for x, z in points]

    (found,) = (c for c in build._strip_checks(traced(closer)) if c["result"] == "fail")
    assert found["check"] == "body: material between front-window and rear-window"


def test_fair_line_loses_small_waves_and_keeps_its_shape():
    arc = [(3000 * math.sin(a / 60), 3000 * math.cos(a / 60)) for a in range(-40, 41)]
    wavy = [(x, z + 1.5 * (-1) ** (i // 2)) for i, (x, z) in enumerate(arc)]
    wavy[0], wavy[-1] = arc[0], arc[-1]
    smooth = fair(wavy, 3.0)
    assert len(smooth) == len(wavy) and (smooth[0], smooth[-1]) == (arc[0], arc[-1])
    assert max(map(math.dist, smooth, wavy)) <= 3.0

    def bends(line):
        steps = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(line, line[1:], strict=False)]
        return sum(b > a for a, b in zip(steps, steps[1:], strict=False))

    assert bends(wavy) > 20 and bends(smooth) == 0
    # A tight bend is held, and a line that is already even stays.
    bend = [(x, 0.0) for x in range(0, 900, 45)] + [(900.0, z) for z in range(0, 900, 45)]
    assert max(map(math.dist, fair(bend, 3.0), bend)) <= 3.0
    assert max(map(math.dist, fair(arc, 3.0), arc)) < 0.2
