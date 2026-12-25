"""Blueprint format and importer. All data is invented."""

import json
from pathlib import Path

import pytest

from ves.generators import commonworlds
from ves.generators.blueprint import (
    Blueprint,
    BlueprintError,
    blueprint_text,
    find_conflicts,
    load_blueprint,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures/generators"
SOURCE, OUTLINES = FIXTURES / "invented-source.json", FIXTURES / "invented-outlines.json"


@pytest.fixture
def sedan():
    return json.loads((FIXTURES / "invented-unibody-sedan.json").read_text("utf-8"))


def refuse(data, text):
    with pytest.raises(ValueError, match=text):
        Blueprint.model_validate(data)


def test_file_round_trip(tmp_path):
    for path in FIXTURES.glob("invented-*-*.json"):
        blueprint = load_blueprint(path)
        assert blueprint_text(blueprint) == path.read_text("utf-8")


def test_committed_fixtures_hold_only_invented_data():
    paths = sorted(FIXTURES.glob("*.json"))
    assert len(paths) == 10 and all(p.name.startswith("invented-") for p in paths)
    for path in FIXTURES.glob("invented-*-*.json"):
        blueprint = load_blueprint(path)
        assert blueprint.purpose == "synthetic_test"
        assert {s.kind for s in blueprint.sources} == {"invented"}


def test_unknown_value_needs_a_reason(sedan):
    sedan["dimensions"]["height"]["value"] = None
    refuse(sedan, "needs a reason")
    sedan["dimensions"]["height"]["reason"] = "Not drawn yet"
    assert Blueprint.model_validate(sedan).size("height") is None
    sedan["dimensions"]["height"]["value"] = 1440
    refuse(sedan, "cannot carry a reason")


def test_names_and_sources_are_checked(sedan):
    height = sedan["dimensions"]["height"]
    refuse(sedan | {"dimensions": {"heigth": height}}, "Unknown dimension: heigth")
    refuse(sedan | {"dimensions": {"height": height | {"source": "other"}}}, "Unlisted source")
    refuse(sedan | {"dimensions": {"height": height | {"basis": "assumed"}}}, "basis")


@pytest.mark.parametrize(
    "purpose,kind", [("synthetic_test", "drawing"), ("preliminary_test", "invented")]
)
def test_purpose_and_sources_must_agree(sedan, purpose, kind):
    sedan["purpose"] = purpose
    sedan["sources"][0]["kind"] = kind
    refuse(sedan, "invented sources only")


def test_lines_run_from_front_to_rear(sedan):
    line = {"source": "invented", "basis": "traced", "points": [[-100, 800, 700], [0, 800, 700]]}
    refuse(sedan | {"feature_lines": {"shoulder": line}}, "front to rear")


def test_conflicts_are_found(sedan):
    assert find_conflicts(Blueprint.model_validate(sedan)) == []
    sedan["dimensions"]["length"]["value"] += 40
    sedan["points"]["roof_peak"]["z"] += 12
    found = {c.subject: c.detail for c in find_conflicts(Blueprint.model_validate(sedan))}
    assert "+40.0 mm" in found["length"] and "+12.0 mm" in found["height"]


def test_load_explains_bad_files(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{}", "utf-8")
    with pytest.raises(BlueprintError, match="purpose"):
        load_blueprint(bad)
    with pytest.raises(BlueprintError, match="Cannot read"):
        load_blueprint(tmp_path / "none.json")


def test_import_turns_the_axis_once_and_keeps_sources():
    assert commonworlds.vehicle_names(SOURCE)[0] == "Invented Hatch"
    wagon = commonworlds.import_vehicle(SOURCE, "Invented Wagon", OUTLINES)
    assert (wagon.purpose, wagon.construction, wagon.body_type) == (
        "preliminary_test",
        "ladder",
        "two_box",
    )
    assert wagon.points["windshield_base"].x == -550 and wagon.points["windshield_base"].y == 0
    assert wagon.points["a_pillar_base"].y == 820  # Left stays left.
    assert wagon.dimensions["length"].basis == "stated"
    assert wagon.dimensions["ground_clearance"].basis == "proposed"
    assert wagon.dimensions["rail_width"].basis == "traced"
    door = wagon.points["rear_door_rear"]
    assert door.x is None and "x" in door.reason
    assert all(s.sha256 for s in wagon.sources)
    assert "vehicle.style" in wagon.not_imported


def test_import_stretches_only_the_middle_of_the_frame():
    wagon = commonworlds.import_vehicle(SOURCE, "Invented Wagon", OUTLINES)
    xs = [p[0] for p in wagon.rail_path.points]
    # The drawing shows 2700 mm; the vehicle has 2900 mm, taken up between 800 and 1800.
    assert xs == [780, 0, -600, -2200, -2900, -3900]
    assert wagon.rail_path.basis == "derived"
    cross = [m.x for m in wagon.members if m.kind == "crossmember"]
    assert cross == [300, pytest.approx(-1280), -3500]


def test_import_reports_contradictions_as_unknown():
    hatch = commonworlds.import_vehicle(SOURCE, "Invented Hatch", OUTLINES)
    assert hatch.size("tunnel_half_width") == 160
    assert hatch.points["floor_kick_up"].x == -2300
    assert hatch.points["floor_kick_end"].x is None
    assert {c.subject for c in hatch.conflicts} == {"floor-kick-up", "chassis-drawing"}


def test_import_without_outline_or_body_type():
    sketch = commonworlds.import_vehicle(SOURCE, "Invented Sketch", OUTLINES)
    assert sketch.body_type is None and sketch.rail_path is None
    assert "chassis outline: the platform has none" in sketch.not_imported


def test_import_refuses_other_files(tmp_path):
    with pytest.raises(BlueprintError, match="Found 0 vehicles"):
        commonworlds.import_vehicle(SOURCE, "Nothing")
    with pytest.raises(BlueprintError, match="schema"):
        commonworlds.import_vehicle(OUTLINES, "Invented Wagon")
    data = json.loads(SOURCE.read_text("utf-8"))
    turned = tmp_path / "turned.json"
    turned.write_text(json.dumps(data | {"datum": data["datum"] | {"x": "forward"}}), "utf-8")
    with pytest.raises(BlueprintError, match="axes"):
        commonworlds.import_vehicle(turned, "Invented Wagon")
    del data["vehicles"][0]["wheel"]
    turned.write_text(json.dumps(data), "utf-8")
    with pytest.raises(BlueprintError, match="wheel"):
        commonworlds.import_vehicle(turned, "Invented Wagon")


def test_import_explains_values_it_cannot_use(tmp_path):
    def outlines(**stations):
        data = json.loads(OUTLINES.read_text("utf-8"))
        data["platforms"]["LAD"]["stations"] |= stations
        path = tmp_path / "outlines.json"
        path.write_text(json.dumps(data), "utf-8")
        return path

    def wagon(path, source=SOURCE):
        return commonworlds.import_vehicle(source, "Invented Wagon", path)

    with pytest.raises(BlueprintError, match="no length"):
        wagon(outlines(stretch=[800, 800]))
    with pytest.raises(BlueprintError, match="cannot use"):
        wagon(outlines(rail=[["front", 480, 640], [0, 410, 720]]))
    folded = [[-780, 480, 640], [0, 410, 720], [-5, 410, 720], [3700, 520, 750]]
    assert (
        "frame rail: 1 points that do not run rearward" in wagon(outlines(rail=folded)).not_imported
    )
    short = json.loads(SOURCE.read_text("utf-8"))
    vehicles = short["vehicles"]
    for vehicle in vehicles.values() if isinstance(vehicles, dict) else vehicles:
        vehicle["supplied"]["wheelbase"] = 1600
    source = tmp_path / "source.json"
    source.write_text(json.dumps(short), "utf-8")
    with pytest.raises(BlueprintError, match="1100 mm shorter .* only 1000 mm"):
        wagon(OUTLINES, source)


def test_more_vehicle_classes_have_a_body_type():
    kinds = ("Sport utility vehicle", "Convertible", "Passenger van", "Minivan", "Spaceship")
    found = [commonworlds._body_type(k) for k in kinds]
    assert found == ["two_box", "three_box", "van", "two_box", None]


def outline(use, view, points, **values):
    known = {"source": "invented", "basis": "traced", "closed": False}
    return known | {"use": use, "view": view, "points": points} | values


SIDE = [[900, 300], [900, 700], [-900, 1400], [-3800, 900], [-3800, 300]]


def test_traced_outlines_are_accepted(sedan):
    sedan["drawings"] = {
        "side-view": {"view": "side", "source": "invented", "mm_per_unit": 5.1, "length": 4700},
        "top-view": {"view": "plan", "source": "invented", "mm_per_unit": 4.9, "length": 4660},
    }
    sedan["outlines"] = {
        "side": outline("silhouette", "side", SIDE, closed=True, drawing="side-view", corners=[1]),
        "plan": outline("silhouette", "plan", [[900, 0], [890, 600], [-3800, 700]], accuracy_mm=4),
        "nose": outline("section", "front", [[800, 300], [850, 600], [0, 900]], x=600),
        "tail": outline("section", "rear", [[800, 300], [850, 600], [0, 950]], x=-3500),
        "door": outline("opening", "side", [[0, 400], [-900, 400], [-900, 900]], closed=True),
        "trunk": outline("panel", "plan", [[-3200, 600], [-3300, 0]], width_basis="derived"),
        "old": outline("reference", "side", [[0, 0], [1, 1]]),
    }
    blueprint = Blueprint.model_validate(sedan)
    assert list(blueprint.traced("section")) == ["nose", "tail"]
    assert list(blueprint.traced("silhouette", "plan")) == ["plan"]
    (found,) = (c for c in find_conflicts(blueprint) if c.subject == "drawing-length")
    assert "4780.0 mm in the blueprint and 4660.0 mm in top-view" in found.detail


@pytest.mark.parametrize(
    ("line", "text"),
    [
        (outline("silhouette", "side", SIDE), "are closed"),
        (outline("section", "plan", [[0, 0], [1, 1]], x=0), "cannot come from"),
        (outline("silhouette", "front", [[800, 900], [0, 300]]), "bottom to top"),
        (outline("silhouette", "plan", [[0, 700], [0, 800]]), "one half width"),
        (outline("silhouette", "plan", [[0, -700], [-10, 800]]), "left half"),
        (outline("section", "front", [[800, 300], [0, 900]]), "station"),
        (outline("section", "front", [[0, 900], [800, 300]], x=0), "bottom to top"),
        (outline("panel", "side", [[0, 0], [5, 5]], corners=[2]), "does not exist"),
        (outline("panel", "side", [[0, 0], [5, 5]], drawing="none"), "names no drawing"),
        (
            outline("opening", "side", [[0, 0], [100, 100], [100, 0], [0, 100]], closed=True),
            "crosses itself",
        ),
    ],
)
def test_unusable_outlines_are_refused(sedan, line, text):
    refuse(sedan | {"outlines": {"line": line}}, text)
