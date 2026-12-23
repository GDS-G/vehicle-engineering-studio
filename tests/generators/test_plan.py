"""Recipes, assumptions and curves, without the CAD kernel. All data is invented."""

import json
import math
import tempfile
from pathlib import Path

import pytest

from ves.cad.recipe import Recipe
from ves.generators import body_shape, build, frame, steps
from ves.generators.__main__ import main
from ves.generators.blueprint import FEATURE_LINES, Blueprint, load_blueprint
from ves.generators.curves import (
    Knot,
    corners,
    interpolate,
    offset_inward,
    running_median,
    spread,
    through,
)
from ves.generators.inputs import Inputs

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures/generators"
NAMES = ["ladder-wagon", "ladder-pickup", "unibody-sedan", "unibody-van"]


def read(name):
    return json.loads((FIXTURES / f"invented-{name}.json").read_text("utf-8"))


def without(data, *names):
    for name in names:
        data["dimensions"].pop(name, None)
        data["points"].pop(name, None)
    return Blueprint.model_validate(data)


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
    assert made.body.at("shoulder", -1400) == (915, 800)
    for name in set(FEATURE_LINES) - {"shoulder"}:
        assert made.body.at(name, -1400) == plain.at(name, -1400)
    lines = made.record()["parts"]["body"]["feature_lines"]
    assert lines["shoulder"] == {"origin": "traced", "crease": False}


def test_regions_cover_the_section_between_neighbouring_lines():
    pairs = list(zip(FEATURE_LINES, FEATURE_LINES[1:], strict=False))
    assert body_shape.REGIONS["underside"] == ("rocker", "rocker")
    assert list(body_shape.REGIONS.values())[1:] == pairs


def test_sections_keep_every_break_of_the_profile():
    shape = body_shape.shape(Inputs(load_blueprint(FIXTURES / "invented-unibody-sedan.json")))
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
        "body": part((-3850, -920, 145), (930, 920, 1440)),
        "frame": part((-3000, -700, 145), (0, 0, 0)),
    }

    def failed(checks):
        return {c["check"] for c in checks if c["result"] == "fail"}

    checks = build._size_checks(made.blueprint, good)
    assert failed(checks) == set()
    assert all(c["mesh_tolerance"] == 0.2 for c in checks if "mirror" not in c["check"])
    long = good | {"body": part((-3850, -920, 145), (940, 920, 1440))}
    assert failed(build._size_checks(made.blueprint, long)) == {
        "body: length",
        "body: front_overhang",
    }
    low = good | {"frame": part((-3000, -700, 120), (0, 0, 0))}
    assert failed(build._size_checks(made.blueprint, low)) == {
        "frame: not below the ground clearance"
    }
    crooked = good | {"body": part((-3850, -920, 145), (930, 920, 1440), 0.4)}
    assert failed(build._size_checks(made.blueprint, crooked)) == {"body: left and right mirror"}
    clear, touching = {"gap_mm": 4.0, "overlap_mm3": 0.0}, {"gap_mm": 0.0, "overlap_mm3": 0.0}
    deep = {"gap_mm": 0.0, "overlap_mm3": 5e5}
    found = {
        "heights": {"top-3": [0.0, 0.4, 5.0, 0.2, 0.1], "side_panel-3": [0.0, 1.0, 2.0, 3.0, 4.0]},
        "points": {"windshield_base": 0.1, "windshield-opening": 2.0, "roof@-1500": 9.0},
        "pairs": {"frame/body": touching, "body/tyre": deep, "body/ok": clear, "body/moved": clear},
    }
    assert failed(build._fit_checks(made, found, {"body/moved": "must overlap"})) == {
        "body: no waves between stations, worst at top-3",
        "body: windshield-opening is open",
        "body: feature lines, worst at roof@-1500",
        "no overlap: frame/body",
        "no overlap: body/tyre",
        "control: must overlap",
    }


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
    assert found.given == value and abs(found.used - value) > 0.05 and found.reason
    assert used is None or found.used == used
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
    steps = build.plan(Blueprint.model_validate(ladder)).left_out()
    assert set(steps) == {"frame: crossmembers", "frame: body-mounts"}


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
