"""Real frames and bodies through the CAD kernel. All data is invented."""

import importlib.util
from pathlib import Path

import pytest

from ves.generators.blueprint import load_blueprint
from ves.generators.build import _frame_checks, _request, build, plan
from ves.generators.measure import measure

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures/generators"
pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


# One of each construction; the body types share their code and are planned in test_plan.py.
@pytest.mark.parametrize("name", ["unibody-sedan", "ladder-pickup"])
def test_frame_and_body_match_the_blueprint_and_clear_each_other(name, tmp_path):
    report = build(load_blueprint(FIXTURES / f"invented-{name}.json"), tmp_path / "out")
    assert {k: v["result"] for k, v in report["build"].items()} == {"frame": "pass", "body": "pass"}
    assert [c for c in report["checks"] if c["result"] != "pass"] == []
    names = {c["check"] for c in report["checks"]}
    assert {"body: length", "body: height", "no overlap: frame/body"} <= names
    assert sum(n.startswith("no overlap") for n in names) == 9
    assert sum(n.startswith("control") for n in names) == 3
    assert {"frame: left and right mirror", "body: left and right mirror"} <= names
    assert any(n.startswith("body: no waves") for n in names)
    assert sum(n.endswith("is open") for n in names) >= 4
    assert report["result"] == "pass"

    # A frame without its rear half, measured with the same request, must not pass.
    from build123d import Box, Pos, export_brep, import_brep

    made = plan(load_blueprint(FIXTURES / f"invented-{name}.json"))
    made.recipes.pop("body")
    whole = import_brep(tmp_path / "out/frame/part.brep").solids()[0]
    middle = whole.bounding_box().center().X
    half = (whole & Pos(middle + 5000, 0, 0) * Box(10000, 9000, 9000)).solids()[0]
    for case, solid in (("whole", whole), ("half", half)):
        (tmp_path / case / "frame").mkdir(parents=True)
        export_brep(solid, tmp_path / case / "frame/part.brep")
        request, _ = _request(made, tmp_path / case)
        checks = _frame_checks(made, measure(request, tmp_path / case, 300))
        failed = {c["check"] for c in checks if c["result"] == "fail"}
        assert ("frame: rear end" in failed and len(failed) > 5) if case == "half" else not failed
