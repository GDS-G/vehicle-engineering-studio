"""Real frames and bodies through the CAD kernel. All data is invented."""

import importlib.util
from pathlib import Path

import pytest

from ves.generators.blueprint import load_blueprint
from ves.generators.build import build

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
