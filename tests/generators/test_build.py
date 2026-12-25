"""Real frames and bodies through the CAD kernel. All data is invented."""

import importlib.util
from pathlib import Path

import pytest

from ves.cad.worker import run_recipe
from ves.generators.blueprint import Blueprint, load_blueprint
from ves.generators.build import _frame_checks, _request, build, plan
from ves.generators.measure import _mesh_points, _mirror_error, measure

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures/generators"
pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


# One of each construction; the body types share their code and are planned in test_plan.py.
@pytest.mark.parametrize("name", ["unibody-sedan", "ladder-pickup", "traced-sedan", "open-bays"])
def test_frame_and_body_match_the_blueprint_and_clear_each_other(name, tmp_path, open_car):
    if name == "open-bays":
        blueprint = Blueprint.model_validate(open_car)
    else:
        blueprint = load_blueprint(FIXTURES / f"invented-{name}.json")
    report = build(blueprint, tmp_path / "out")
    # One opening for rear window and trunk leaves no skin between them, so the bar is a part.
    parts = {"frame", "body"} | ({"rear-window-bar"} if name == "open-bays" else set())
    assert {k: v["result"] for k, v in report["build"].items()} == dict.fromkeys(parts, "pass")
    left = [c["check"] for c in report["checks"] if c["result"] != "pass"]
    assert left == []
    names = {c["check"] for c in report["checks"]}
    assert {"body: length", "body: height", "no overlap: frame/body"} <= names
    # The bar belongs to the body and touches it, but neither the frame nor a tyre.
    assert sum(n.startswith("no overlap") for n in names) == (14 if name == "open-bays" else 9)
    assert ("touch: body/rear-window-bar" in names) == (name == "open-bays")
    assert sum(n.startswith("control") for n in names) == 3
    assert {"frame: left and right mirror", "body: left and right mirror"} <= names
    assert any(n.startswith("body: wall thickness") for n in names)
    assert any(n.startswith("body: no waves") for n in names)
    assert sum(n.endswith("is open") for n in names) >= 4
    assert report["result"] == "pass"
    if name in ("traced-sedan", "open-bays"):
        assert "body: distance to the side outline, average" in names
        assert "body: distance to the plan outline, average" in names
        for section in ("cabin", "hood") if name == "traced-sedan" else ("cabin", "hood", "trunk"):
            assert f"body: distance to the {section} outline, average" in names
        if name == "traced-sedan":
            _finds_a_part_on_one_side(tmp_path / "out/body/part.brep")
        return  # Its frame differs from the first sedan's only in width.

    # Damaged frames, measured with the same request, must not pass.
    from build123d import Box, Pos, export_brep, import_brep

    made = plan(load_blueprint(FIXTURES / f"invented-{name}.json"))
    made.recipes.pop("body")
    whole = import_brep(tmp_path / "out/frame/part.brep").solids()[0]
    middle = whole.bounding_box().center().X
    half = (whole & Pos(middle + 5000, 0, 0) * Box(10000, 9000, 9000)).solids()[0]
    cases = {"whole": whole, "half": half, "solid": _without_bores(made, tmp_path / "uncut")}
    if name == "unibody-sedan":
        x, y, z = max(
            (p for k, p in made.frame.marks.items() if k.startswith("rear-floor-edge")),
            key=lambda p: -p[0],
        )
        cut = whole
        for side in (1, -1):
            cut -= Pos(x + 190, side * y, z) * Box(400, 400, 400)
        cases["corners"] = max(cut.solids(), key=lambda s: s.volume)
        for case, group in (
            ("strips", "side-floor"),
            ("hole", "floor"),
            ("rear hole", "rear-floor"),
        ):
            marks = [p for k, p in made.frame.marks.items() if k.startswith(f"{group}@")]
            x, y, z = marks[len(marks) // 2]
            cut = whole
            for side in (1, -1):
                cut -= Pos(x + 60, side * (y + 20), z) * Box(
                    400, 150 if case == "strips" else 300, 60
                )
            cases[case] = max(cut.solids(), key=lambda s: s.volume)
    expected = {
        "whole": set(),
        "half": {"frame: rear end"},
        "solid": {"frame: rail-hollow" if name == "ladder-pickup" else "frame: sill-hollow"},
        "corners": {"frame: rear-floor-edge"},
        "strips": {"frame: side-floor"},
        "hole": {"frame: floor"},
        "rear hole": {"frame: rear-floor"},
    }
    for case, solid in cases.items():
        (tmp_path / case / "frame").mkdir(parents=True)
        export_brep(solid, tmp_path / case / "frame/part.brep")
        request, _ = _request(made, tmp_path / case)
        checks = _frame_checks(made, measure(request, tmp_path / case, 300))
        failed = {c["check"].partition(",")[0] for c in checks if c["result"] == "fail"}
        assert expected[case] <= failed and bool(expected[case]) == bool(failed), case


def test_skin_is_measured_from_outside(tmp_path):
    """A skin that lies as deep as the wall is thick is wrong, although a surface is near."""
    from build123d import Box, Pos, export_brep

    hollow = Box(400, 400, 400) - Box(500, 340, 340)  # Open at both ends.
    foil = Pos(600, 0, 0) * Box(100, 100, 0.005)
    (tmp_path / "body").mkdir()
    out = [0.0, 1.0, 0.0]
    places = {"right": 200.0, "one wall too far in": 170.0, "too far out": 212.0}
    skin = {
        n: {"part": "body", "at": [0.0, y, 0.0], "out": out, "along": ""} for n, y in places.items()
    }
    skin["outline"] = {"part": "body", "at": [0.0, 205.0, 0.0], "out": out, "along": "z"}
    skin["far"] = {"part": "body", "at": [0.0, 900.0, 0.0], "out": out, "along": "z"}
    request = {
        "parts": {"body": str(tmp_path / "body/part.brep")},
        "cylinders": {},
        "points": {},
        "pairs": [],
        "lines": {},
    }
    walls = {"wall": [[0.0, 200.0, 0.0], out]}
    export_brep(hollow, tmp_path / "body/part.brep")
    found = measure(request | {"skin": skin, "walls": walls}, tmp_path, 300)
    expected = {"right": 0, "one wall too far in": 30, "too far out": -12, "outline": -5}
    assert found["skin"].pop("far") is None
    assert found["skin"] == pytest.approx(expected, abs=0.05)
    assert found["walls"]["wall"] == pytest.approx(30)

    export_brep(foil, tmp_path / "body/part.brep")
    walls = {"foil": [[600.0, 0.0, 0.0], [0.0, 0.0, 1.0]], "none": [[0.0, 0.0, 0.0], out]}
    found = measure(request | {"skin": {}, "walls": walls}, tmp_path, 300)
    assert found["walls"] == {"foil": 0.0, "none": None}


@pytest.mark.cad
def test_depth_of_a_flange_counts_from_the_door_over_it(tmp_path):
    """The built skin can lie some millimetres off the plan, and then a good flange looked wrong."""
    from build123d import Box, Pos, export_brep

    from ves.generators.build import measure

    solids = {"body": Box(100, 10, 100), "door": Pos(20, 25, 0) * Box(60, 2, 100)}
    for name, solid in solids.items():
        export_brep(solid.solids()[0], tmp_path / f"{name}.brep")
    out = [0.0, 1.0, 0.0]
    walls = {
        "under the door": [[20.0, 34.0, 0.0], out],
        "beside the door": [[-30.0, 34.0, 0.0], out],
        "far from its door": [[20.0, 45.0, 0.0], out],
    }
    request = {
        "parts": {name: str(tmp_path / f"{name}.brep") for name in solids},
        "pairs": [],
        "walls": walls,
        "covers": dict.fromkeys(walls, "door"),
    } | {key: {} for key in ("cylinders", "points", "lines", "skin")}
    depths = measure(request, tmp_path, 300)["depths"]
    expected = {"under the door": 21, "beside the door": 29, "far from its door": 40}
    assert depths == pytest.approx(expected, abs=0.01)


def _finds_a_part_on_one_side(file):
    from build123d import Box, Pos, import_brep

    body = import_brep(file).solids()[0]
    box = body + Pos(-1600, -890, 700) * Box(300, 80, 60)
    assert _mirror_error(body, _mesh_points(body)) < 0.1
    assert _mirror_error(box.solids()[0], _mesh_points(box.solids()[0])) > 20


def _without_bores(made, output):
    """The frame before its tubes are hollowed out."""
    from build123d import import_brep

    recipe = made.recipes["frame"]
    ids = [s["id"] for s in recipe["steps"]]
    last = next(i for i, name in enumerate(ids) if name in ("solid-frame", "solid-floor"))
    kept = [s for s in recipe["steps"][:last] if "bore" not in s["id"]]
    final = recipe["steps"][last] | {"id": ids[-1]}
    run_recipe(recipe | {"steps": [*kept, final]}, output, timeout_s=300)
    return import_brep(output / "part.brep").solids()[0]
