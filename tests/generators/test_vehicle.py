"""From a studio project to a vehicle: the five functions of the vehicle-build job."""

import hashlib
import json
import math
import struct
import tempfile
from pathlib import Path
from uuid import uuid5

import pytest
from project import SPACE, project_outlines, specification

from ves.buildrules.subject import Subject
from ves.cad.worker import load_recipe
from ves.contracts import VehicleSpec
from ves.generators import build as builder
from ves.generators import vehicle
from ves.generators.build import GeneratorError
from ves.generators.concerns import concerns
from ves.outline import Outline, OutlineDrawing, curve

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures/generators"
TYRES = {"tyre_diameter_mm": 670.0, "tyre_width_mm": 225.0}


@pytest.fixture
def outside():
    """A folder outside the checkout: results of a project are refused inside one."""
    with tempfile.TemporaryDirectory() as folder:
        yield Path(folder)


def blueprint(outlines=None, **changes):
    lines = project_outlines() if outlines is None else outlines
    return vehicle.project_blueprint(specification(**changes), lines, "invented-car")


def test_project_gives_sizes_and_lines_in_the_frame_of_a_blueprint():
    found = blueprint(**TYRES)
    assert found.purpose == "preliminary_test"
    assert (found.size("front_track"), found.size("rear_track")) == (1580, 1580)
    assert (found.size("tyre_diameter"), found.size("tyre_width")) == (670, 225)
    assert {s.kind for s in found.sources} == {"specification", "tracing"}
    # Outlines lie midway between the axles, blueprints begin at the front axle.
    side = next(o for o in project_outlines() if o.slug == "side")
    moved = builder.placed(found).outlines["side"]
    assert moved.outline_id == side.outline_id
    assert max(abs(a[0] - b[0]) for a, b in zip(moved.points, side.points, strict=True)) < 1e-6


@pytest.mark.parametrize(
    "size, words",
    [
        ({"tyre_diameter_mm": 3000.0}, "front and rear tyre would meet"),
        ({"tyre_diameter_mm": 1500.0}, "not below the height"),
        ({"tyre_width_mm": 1700.0}, "left and right tyre would meet"),
    ],
)
def test_impossible_tyres_are_a_conflict_and_the_vehicle_is_still_planned(size, words):
    check = vehicle.quick_check(blueprint(**(TYRES | size)), plan=True)
    [said] = [i for i in check.conflicts if words in i.sentence]
    assert said.field == next(iter(size))
    assert not any("could not be made into a body" in i.sentence for i in check.missing)
    made = builder.plan(blueprint(**(TYRES | size)))
    assert made.body is not None and "body" not in made.failed


def test_picture_of_an_outline_is_kept_for_the_places_to_look_at():
    lines = project_outlines()
    drawing = {"sha256": "sha256:" + "7" * 64, "view": "left", "mm_per_pixel": 2.0}
    side = next(o for o in lines if o.slug == "side").model_dump(mode="json")
    side["drawing"] = drawing | {"position_mm": [0, 700]}
    lines = [Outline.model_validate(side) if o.slug == "side" else o for o in lines]
    found = vehicle.project_blueprint(specification(**TYRES), lines, "car").outlines
    assert found["side"].picture_sha256 == drawing["sha256"]
    assert found["plan"].picture_sha256 is None


def drawn(tilt=None, error=None):
    seen = {
        "sha256": "sha256:" + "ab" * 32,
        "view": "left",
        "mm_per_pixel": 2.0,
        "position_mm": (0, 0),
    }
    return OutlineDrawing(**seen, tilt_degrees=tilt, tilt_error_degrees=error)


@pytest.mark.parametrize(
    "tilt, error, expected",
    [(None, None, None), (3.0, 0.5, (3.0, 0.5)), (-2.0, None, (-2.0, 1.0)), (0.0, 0.0, (0.0, 0.1))],
)
def test_tilt_of_a_drawing_reaches_the_generator(tilt, error, expected):
    outlines = [o.model_copy(update={"drawing": drawn(tilt, error)}) for o in project_outlines()]
    for line in blueprint(outlines).outlines.values():
        assert (line.tilt and (line.tilt.degrees, line.tilt.error_degrees)) == expected


def panel_line(slug, panel, points, closed=True, view="side"):
    return Outline(
        outline_id=uuid5(SPACE, slug),
        slug=slug,
        view=view,
        use="panel",
        closed=closed,
        points=points,
        corners=list(range(len(points))) if closed else [],
        panel=panel,
        provenance="Invented for tests",
    )


def test_named_panel_of_the_project_becomes_a_part_of_its_kind():
    door = [(150, 350), (650, 350), (650, 800), (150, 800)]
    again = [(200, 380), (600, 380), (600, 780), (200, 780)]
    lines = [
        *project_outlines(),
        panel_line("first", "front_door", door),
        panel_line("second", "front_door", again),
        panel_line("hem", "rear_door", [(-900, 500), (-700, 500)], closed=False),
        panel_line("crease", None, [(-900, 600), (-700, 600)], closed=False),
    ]
    found = blueprint(lines)
    made = builder.plan(found)
    kinds = {seam.kind for seam, _ in made.panels.values()}
    assert kinds == {"front_door"} and len(made.panels) == 2  # Left and right.
    assert ["front door" in c.detail for c in found.conflicts].count(True) == 1
    listed = {c["id"]: c for c in concerns(made) if c["code"].startswith("panel_")}
    # An open line without a name is only a line on the skin.
    assert set(listed) == {"panel-twice-second", "panel-open-hem"}
    low, high = listed["panel-open-hem"]["box_mm"][:3], listed["panel-open-hem"]["box_mm"][3:]
    assert [low[0], high[0], low[2], high[2]] == pytest.approx([-900, -700, 500, 500], abs=1)
    assert low[1] > 500


def test_open_panel_line_is_named_before_the_build():
    ring = [(500, 600), (500, 300), (-300, 300), (-300, 600)]
    lines = [*project_outlines(), panel_line("door-line", "front_door", ring, closed=False)]
    check = vehicle.quick_check(blueprint(lines))
    [item] = [i for i in check.left_out if i.code == "panel_left_out"]
    assert "door-line is open" in item.sentence and "no part is made" in item.sentence
    assert item in check.missing and check.buildable


def test_glass_and_ground_clearance_are_measured_on_the_side_outline():
    found = builder.placed(blueprint())
    foot, head, back = (
        found.points[n] for n in ("windshield_base", "a_pillar_top", "backlight_base")
    )
    # Where the invented car was drawn with them.
    assert abs(foot.x - 815) < 25 and abs(foot.z - 920) < 25
    assert abs(head.x - 435) < 25 and abs(head.z - 1350) < 25
    assert abs(back.x + 1766) < 25 and abs(back.z - 904) < 25
    assert found.size("ground_clearance") == pytest.approx(145, abs=0.5)
    items = vehicle.quick_check(blueprint()).assumptions
    # The plan is complete, and the check says that the kernel has not seen the body yet.
    [later] = [i for i in items if i.code == "checked_in_build"]
    assert later.part == "body" and "only in the build" in later.sentence
    assert "buildable" not in later.sentence and "can be built" not in later.sentence
    items = [i for i in items if i is not later]
    assert {i.code for i in items} == {"measured_from_outline"}
    assert {i.field for i in items} == {"outline:side"}


def test_smooth_hood_without_a_windshield_is_built_with_an_assumption():
    side = next(o for o in project_outlines() if o.slug == "side")
    egg = [(2300, 400), (1000, 1050), (0, 1300), (-1000, 1400), (-2400, 1300), (-2400, 300)]
    egg = side.model_copy(update={"points": [*egg, (2300, 300)], "corners": [4, 5, 6]})
    check = vehicle.quick_check(blueprint([egg]))
    assert check.buildable
    [assumed] = [i for i in check.assumptions if i.code == "assumed"]
    assert "windshield" in assumed.sentence and assumed.field == "outline:side"


def test_tyre_sizes_are_never_assumed():
    check = vehicle.quick_check(blueprint(), plan=True)
    assert check.buildable
    assert {(i.field, i.part) for i in check.missing} == {
        (field, part) for field in TYRES for part in ("body", "frame")
    }
    assert {i.code for i in check.missing + check.left_out} == {"missing"}
    made = builder.plan(blueprint())
    assert list(made.recipes) == ["body"]
    assert not [s for s in made.recipes["body"]["steps"] if "housing" in s["id"]]
    assert not [i for i in vehicle.quick_check(blueprint(**TYRES)).missing if "tyre" in i.sentence]


def test_check_without_planning_says_that_its_assumptions_are_not_complete():
    quick, full = (vehicle.quick_check(blueprint(**TYRES), plan=p) for p in (False, True))
    assert not quick.assumptions_complete and full.assumptions_complete
    assert len(full.assumptions) > len(quick.assumptions) + 10
    names = [i.sentence.split(":")[0] for i in full.assumptions]
    assert "Roof peak, height above the ground" in names
    assert not [n for n in names if n.endswith((".x", ".y", ".z")) or "_" in n]
    assert not full.left_out
    assert any(i.sentence.startswith("Tunnel half width") for i in full.assumptions)


@pytest.mark.parametrize(
    "changes,outlines,field",
    [
        ({}, [], "outline:side"),
        ({"body_type": None}, None, "body_type"),
        (
            {
                "wheelbase_mm": None,
                "unknown_reasons": {"wheelbase_mm": "?", "rim_diameter_in": "?"},
            },
            None,
            "wheelbase_mm",
        ),
    ],
)
def test_only_what_gives_no_body_at_all_is_refused(changes, outlines, field, tmp_path):
    found = blueprint(outlines, **changes)
    check = vehicle.quick_check(found, plan=True)
    assert not check.buildable
    assert "checked_in_build" not in {i.code for i in check.assumptions}  # No body is planned.
    assert field in {i.field for i in check.missing if i.part == "body"}
    with pytest.raises(GeneratorError) as refused:
        vehicle.build_vehicle(found, tmp_path / "new")
    assert refused.value.code == "missing_input"
    assert not (tmp_path / "new").exists()


def test_ladder_vehicle_gets_its_body_and_an_assumed_rail():
    check = vehicle.quick_check(blueprint(construction="ladder", **TYRES), plan=True)
    assert check.buildable
    assert check.left_out == []
    assert any(i.sentence.startswith("Rail path") for i in check.assumptions)


def test_length_and_wheelbase_stay_and_the_overhangs_give_way():
    # The contract refuses this until schema 1.5, so the copy is changed after it was made.
    spec = specification().model_copy(update={"length_mm": 4880.0})
    found = vehicle.project_blueprint(spec, project_outlines(), "invented-car")
    front, rear = found.size("front_overhang"), found.size("rear_overhang")
    assert (found.size("length"), found.size("wheelbase")) == (4880, 2790)
    assert front + rear == pytest.approx(4880 - 2790)
    assert front / rear == pytest.approx(930 / 1060, abs=0.01)
    [item] = [i for i in vehicle.quick_check(found).conflicts if "overhangs" in i.sentence]
    assert item.field == "length_mm" and "4880" in item.sentence and "4780" in item.sentence


def test_sizes_that_are_not_written_are_measured_on_the_outlines():
    names = ("front_overhang_mm", "rear_overhang_mm", "width_mm", "height_mm")
    unknown = {n: "?" for n in (*names, "rim_diameter_in")}
    found = blueprint(**dict.fromkeys(names), unknown_reasons=unknown)
    assert found.size("front_overhang") == pytest.approx(930, abs=2)
    assert found.size("body_width") == pytest.approx(1810, abs=2)
    assert found.size("height") == pytest.approx(1440, abs=2)
    fields = {i.sentence.split(" ")[0] for i in vehicle.quick_check(found).assumptions}
    assert {"Front", "Rear", "Overall"} <= fields


def test_contradictions_are_reported_and_do_not_stop_the_build():
    spec = specification(**TYRES).model_copy(update={"track_mm": 1900.0})
    second = project_outlines()[0]
    second = second.model_copy(update={"slug": "other-side"})
    found = vehicle.project_blueprint(spec, [*project_outlines(), second], "invented-car")
    check = vehicle.quick_check(found)
    assert check.buildable
    text = {i.field: i.sentence for i in check.conflicts}
    assert "1900" in text["front_track_mm"] and "1810" in text["front_track_mm"]
    assert any("other-side" in i.sentence for i in check.conflicts)


def test_two_outlines_of_the_same_name_are_told_apart():
    lines = project_outlines()
    windows = [o.model_copy(update={"slug": "window"}) for o in lines if o.use == "opening"]
    found = blueprint([o for o in lines if o.use != "opening"] + windows)
    assert sum(n.startswith("window-") for n in found.outlines) == len(windows) == 3


def test_unusable_data_is_refused_with_a_sentence():
    with pytest.raises(GeneratorError) as refused:
        vehicle.project_blueprint(specification(), project_outlines(), "Not a slug!")
    assert refused.value.code == "unusable_project" and refused.value.message


def test_output_of_a_project_stays_outside_a_checkout(outside):
    assert vehicle.unsuitable_folder("preliminary_test", outside) is None
    (outside / ".git").mkdir()
    assert "Git checkout" in vehicle.unsuitable_folder("preliminary_test", outside)
    assert vehicle.unsuitable_folder("synthetic_test", outside) is None


def test_loose_parts_are_listed_with_what_they_wait_for():
    built = {"frame": {"result": "pass"}, "body": {"result": "pass"}}

    def listed(**gaps):
        pairs = {k.replace("__", "/").replace("_", "-"): {"gap_mm": v} for k, v in gaps.items()}
        found = vehicle.not_modelled({"build": built, "measured": {"pairs": pairs}})
        return {i["name"]: (i["waits_for"], i["unattached"]) for i in found}

    tyre = {"frame__tyre_front_left": 50.0, "body__tyre_front_left": 40.0}
    wrong = {"frame__misplaced_tyre_frame": 0.0}  # A control, not a part of the vehicle.
    assert listed(frame__body=12.0, **tyre, **wrong) == {
        "mounts": (["body-mount"], [{"part": "frame", "gap_mm": 12.0}]),
        "wheel-hubs": (["wheel-hub"], [{"part": "tyre-front-left", "gap_mm": 40.0}]),
    }
    assert listed(frame__body=0.0) == {}
    far = listed(frame__body=50.0)["mounts"][1]
    assert far == [{"part": "frame", "gap_mm": None}]


def test_long_reports_are_shortened_and_say_so():
    check = {"code": "x", "field": None, "part": "body", "sentence": "s" * 400}
    report = {
        "checks": [check | {"result": "pass"}] * 900 + [check | {"result": "fail"}],
        "assumptions": [check] * 300,
        "changed": [],
        "conflicts": [],
        "left_out": [],
        "details": {"private": 1},
    }
    found = vehicle.summary(report)
    assert len(json.dumps(found).encode()) <= vehicle.SUMMARY_BYTES
    assert "details" not in found
    assert found["checks"][0]["result"] == "fail"
    assert found["shortened"]["assumptions"] + len(found["assumptions"]) == 300
    assert found["shortened"]["checks"] + len(found["checks"]) == 901


def _glb(path: Path) -> dict:
    data = path.read_bytes()
    size = struct.unpack_from("<I", data, 12)[0]
    assert struct.unpack_from("<I", data, 8)[0] == len(data)
    return json.loads(data[20 : 20 + size])


@pytest.mark.cad
def test_part_that_fails_is_reported_and_the_other_is_written(outside, monkeypatch):
    real = builder.run_recipe

    def failing(recipe, output, **more):
        if output.name == "body":
            raise builder.CadError("kernel_failed", "The invented failure")
        return real(recipe, output, **more)

    monkeypatch.setattr(builder, "run_recipe", failing)
    report = vehicle.build_vehicle(blueprint(**TYRES), outside / "new", 600)
    assert report["result"] == "fail"
    parts = {p["name"]: p for p in report["parts"]}
    assert parts["frame"]["built"] and not parts["body"]["built"]
    # In words for the window, which shows them as they are.
    assert "could not finish it" in parts["body"]["message"]
    assert "invented" not in parts["body"]["message"]
    assert "The body is missing" in "".join(i["sentence"] for i in report["left_out"])
    first = report["concerns"][0]
    assert (first["id"], first["severity"]) == ("missing-body", "high")
    assert parts["body"]["files"] == {"step": None}
    assert {n["name"] for n in _glb(outside / "new/vehicle.glb")["nodes"]} == {"vehicle", "frame"}
    # The rule check reads this file, and must not say that nothing is missing.
    subject = Subject.model_validate_json((outside / "new/subject.json").read_text("utf-8"))
    assert [p.name for p in subject.parts] == ["frame"]
    [lost] = subject.missing
    assert (lost.name, lost.role, lost.reason) == ("body", "body", parts["body"]["message"])


@pytest.mark.cad
def test_project_becomes_parts_an_assembly_and_a_view(outside):
    steps = []
    output = outside / "new"
    found = blueprint(**TYRES)
    report = vehicle.build_vehicle(found, output, 1800, lambda *step: steps.append(step))
    # Nobody gave the floor tunnel. It is assumed and shown, and the vehicle is complete.
    assert "assumed-tunnel_half_width" in {c["id"] for c in report["concerns"]}
    assert report["result"] == "pass"
    assert [c["sentence"] for c in report["checks"] if c["result"] == "fail"] == []
    assert [c for c in report["checks"] if c["result"] == "not_measured"] == []
    assert {p["name"]: p["result"] for p in report["parts"]} == {"frame": "pass", "body": "pass"}

    named = [report["files"], *(p["files"] for p in report["parts"])]
    files = {name for group in named for name in group.values()}
    assert files == {p.name for p in output.iterdir()} and all(
        p.is_file() for p in output.iterdir()
    )
    assert steps[0] == ("Planning the parts", 0, 5) and steps[-1] == ("Done", 5, 5)
    assert [s[1] for s in steps] == sorted(s[1] for s in steps)

    ids = {str(o.outline_id) for o in project_outlines() if o.use in ("silhouette", "section")}
    assert {v["outline"] for v in report["views"]} == ids
    assert all(abs(v["largest_mm"]) < 10 for v in report["views"])

    subject = json.loads((output / report["files"]["subject"]).read_text("utf-8"))
    assert subject["vehicle"] == str(found.vehicle_id)
    assert [(p["name"], p["role"]) for p in subject["parts"]] == [
        ("frame", "frame"),
        ("body", "body"),
    ]

    document = _glb(output / "vehicle.glb")
    nodes = [n for n in document["nodes"] if "mesh" in n]
    assert [n["extras"]["ves_part"] for n in nodes] == ["frame", "body"]
    corners = [
        document["accessors"][p["attributes"]["POSITION"]]
        for n in nodes
        for p in document["meshes"][n["mesh"]]["primitives"]
    ]
    length = max(a["max"][0] for a in corners) - min(a["min"][0] for a in corners)
    assert length == pytest.approx(4.78, abs=0.01)  # Metres, along X.
    text = (output / "assembly.step").read_text("utf-8", "replace")
    assert "PRODUCT('frame'" in text and "PRODUCT('body'" in text

    short = vehicle.summary(report)
    assert short["shortened"] == {} and len(json.dumps(short).encode()) < 256 * 1024


def test_parts_are_named_for_the_build_rules(tmp_path):
    names = ["body", "lid", "front-door-left", "front-door-right", "flap"]
    kinds = {"lid": "trunk", "flap": None} | dict.fromkeys(names[2:4], "front_door")
    for name in names:
        (tmp_path / f"{name}.step").write_text(name, "utf-8")
    record = {"panels": {name: {"kind": kind} for name, kind in kinds.items()}}
    found = blueprint()
    subject = vehicle._subject(found, record, names, tmp_path)
    assert {p["name"]: p["role"] for p in subject["parts"]} == {
        "body": "body",
        "lid": "trunk-lid",
        "front-door-left": "front-door",
        "front-door-right": "front-door",
        "flap": "panel",
    }
    assert subject["parts"][0]["sha256"] == "sha256:" + hashlib.sha256(b"body").hexdigest()
    assert subject["vehicle"] == str(specification().vehicle_id)
    # Accepted deviations of a project never apply to a blueprint from a file.
    alone = found.model_copy(update={"vehicle_id": None})
    assert vehicle._subject(alone, record, [], tmp_path)["vehicle"] == "invented-car"
    assert "vehicle_id" not in alone.model_dump()


def test_planned_parts_that_are_not_there_are_named_for_the_build_rules(tmp_path):
    """Otherwise the rule check would say that nothing is missing."""
    (tmp_path / "body.step").write_text("body", "utf-8")
    ring = [(0, 700), (500, 700), (500, 1000), (0, 1000)]
    lines = [*project_outlines(), panel_line("tailgate", "trunk", ring, view="rear")]
    record = {
        "panels": {"hood": {"kind": "hood"}},
        "left_out": {"build: hood": ["Its solid was not valid"], "panel: tailgate": ["rear"]},
        "places": [],
        "places_left_out": [
            {"kind": "seam", "name": "seam-hood", "parts": ["hood", "body"], "reason": "No part"},
            {"kind": "ledge", "name": "windshield-ledge", "parts": [], "reason": "Not built"},
        ],
    }
    report = {
        "parts": [
            {"name": "frame", "built": False, "message": None},
            {"name": "body", "built": True, "message": None},
            {"name": "hood", "built": False, "message": "Its solid was not valid"},
        ]
    }
    stated = vehicle._subject(blueprint(lines), record, ["body"], tmp_path, report)
    subject = Subject.model_validate(stated)
    assert [p.name for p in subject.parts] == ["body"]
    missing = {p.name: p for p in subject.missing}
    assert {n: p.role for n, p in missing.items()} == {
        "frame": "frame",
        "hood": "hood",
        "tailgate": "trunk-lid",
    }
    assert missing["hood"].reason == "Its solid was not valid"
    assert "drawn in the rear view" in missing["tailgate"].reason
    assert [p.name for p in subject.left_out] == ["seam-hood", "windshield-ledge"]
    # A body that is lost stands there like any other part, with the words of the report.
    (tmp_path / "frame.step").write_text("frame", "utf-8")
    lost = "The kernel could not finish it: its surfaces cross each other"
    report = {
        "parts": [
            {"name": "frame", "built": True, "message": None},
            {"name": "body", "built": False, "message": lost},
        ]
    }
    record = {"panels": {}, "left_out": {}, "places": [], "places_left_out": []}
    stated = vehicle._subject(blueprint(lines[:-1]), record, ["frame"], tmp_path, report)
    subject = Subject.model_validate(stated)
    assert [(p.name, p.role, p.reason) for p in subject.missing] == [("body", "body", lost)]


def test_outline_of_the_project_is_the_curve_that_was_drawn():
    """Openings are cut along the line of the drawing window, less its smallest waves."""
    from ves.generators.outlines import opening_line

    window = next(o for o in project_outlines() if o.slug == "front-window")
    drawn = curve(window.points, True, window.corners)
    cut = opening_line(window)
    for x, z in drawn:
        assert min(_away((x, z), a, b) for a, b in zip(cut, [*cut[1:], cut[0]], strict=True)) < 0.6


def _away(p, a, b):
    dx, dz = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dz) / (dx * dx + dz * dz)))
    return ((p[0] - a[0] - t * dx) ** 2 + (p[1] - a[1] - t * dz) ** 2) ** 0.5


def by_hand(count):
    """The side outline as a person clicks it: a few points, corners marked at the glass."""
    side = next(o for o in project_outlines() if o.slug == "side")
    line = curve(side.points, True, side.corners)[:-1]
    marks = sorted(
        {
            min(range(len(line)), key=lambda i: math.dist(line[i], side.points[c]))
            for c in side.corners
        }
    )
    apart = sum(math.dist(a, b) for a, b in zip(line, [*line[1:], line[0]], strict=True)) / count
    points, corners, run = [], [], math.inf
    for i, p in enumerate(line):
        run += math.dist(p, line[i - 1]) if i else 0
        if i in marks:
            corners.append(len(points))
        elif run < apart:
            continue
        points.append(p)
        run = 0.0
    return side.model_copy(update={"points": points, "corners": corners})


def with_side(side):
    return [side, *(o for o in project_outlines() if o.slug != "side")]


@pytest.mark.parametrize("count", [6, 8, 10, 12, 15, 20, 30, 60])
def test_outline_clicked_by_hand_can_be_planned(count):
    check = vehicle.quick_check(blueprint(with_side(by_hand(count)), **TYRES), plan=True)
    assert check.buildable, check.missing


@pytest.mark.parametrize(
    "change",
    [
        lambda x, z: (0.05 * x, 0.05 * z),
        lambda x, z: (0.3 * x, 0.3 * z),
        lambda x, z: (0.5 * x, 0.5 * z),
        lambda x, z: (x + 1400, z),
        lambda x, z: (x - 1400, z),
    ],
)
def test_side_outline_at_a_wrong_scale_or_place_says_so(change):
    side = next(o for o in project_outlines() if o.slug == "side")
    side = side.model_copy(update={"points": [change(*p) for p in side.points]})
    found = blueprint(with_side(side))
    check = vehicle.quick_check(found)
    assert not check.buildable
    [first] = [i for i in check.missing if i.code == "outline_misplaced"]
    assert "does not cover both" in first.sentence and first.field == "outline:side"
    assert len([i for i in check.missing if i.field == "outline:side"]) == 1
    with pytest.raises(GeneratorError, match="scale"):
        vehicle.build_vehicle(found, Path("never-made"))


def test_opening_beside_the_body_is_left_out_and_the_car_is_built():
    lines = [
        o.model_copy(update={"points": [(y, z + 600) for y, z in o.points]})
        if o.slug == "windshield"
        else o
        for o in project_outlines()
    ]
    check = vehicle.quick_check(blueprint(lines, **TYRES), plan=True)
    assert check.buildable
    assert any("does not lie on the body" in i.sentence for i in check.left_out)


@pytest.mark.parametrize("name,other", [("front", "rear"), ("rear", "front")])
def test_one_written_overhang_is_used_and_gives_the_other(name, other):
    fields = {"front_overhang_mm": None, "rear_overhang_mm": None, f"{name}_overhang_mm": 700.0}
    unknown = {f"{other}_overhang_mm": "?", "rim_diameter_in": "?"}
    found = blueprint(**fields, unknown_reasons=unknown)
    assert found.size(f"{name}_overhang") == 700 and found.size(f"{other}_overhang") == 1290
    [item] = [i for i in vehicle.quick_check(found).conflicts if "overhang" in i.sentence]
    assert item.field == f"{name}_overhang_mm" and "700" in item.sentence


def test_written_overhangs_that_the_outline_does_not_show_are_named():
    found = blueprint(front_overhang_mm=700.0, rear_overhang_mm=1290.0)
    fields = {i.field for i in vehicle.quick_check(found).conflicts}
    assert {"front_overhang_mm", "rear_overhang_mm"} <= fields


def test_written_length_is_named_once_and_the_outline_is_moved():
    spec = specification(**TYRES).model_copy(update={"length_mm": 4800.0})
    found = vehicle.project_blueprint(spec, project_outlines(), "invented-car")
    check = vehicle.quick_check(found, plan=True)
    assert len([i for i in check.conflicts if "4800" in i.sentence]) == 1
    made = builder.plan(found)
    assert made.body.traced.nose - made.body.traced.tail == pytest.approx(4800, abs=1)


def test_summary_is_measured_as_the_job_writes_it():
    item = {"code": "x", "field": None, "part": "body", "sentence": "ü" * 400}
    lists = ("assumptions", "changed", "concerns", "conflicts", "left_out")
    report = {name: [item] * 400 for name in lists}
    report["checks"] = [item | {"result": "pass"}] * 400
    assert len(json.dumps(vehicle.summary(report))) <= vehicle.SUMMARY_BYTES


@pytest.mark.cad
def test_car_from_outlines_clicked_by_hand_is_built(outside):
    steps = []
    spec = specification(**TYRES).model_copy(update={"length_mm": 4800.0})
    found = vehicle.project_blueprint(spec, with_side(by_hand(15)), "invented-car")
    report = vehicle.build_vehicle(found, outside / "new", 1800, lambda *s: steps.append(s))
    assert all(p["built"] for p in report["parts"])
    checks = report["details"]["checks"]
    [length] = [c for c in checks if c["check"] == "body: length"]
    assert length["result"] == "pass" and length["expected"] == 4800
    used = {
        (m["view"], m["place"]): m["used_mm"] for m in report["details"]["moved_to_written_sizes"]
    }
    for view in ("side", "plan"):
        assert used[view, "nose"] - used[view, "tail"] == pytest.approx(4800, abs=0.1)
    # In the project's coordinates, whose origin lies midway between the axles.
    nose = used["side", "nose"] + 2790 / 2
    [said] = [c["sentence"] for c in report["changed"] if c["sentence"].startswith("side, nose")]
    assert f"moved to {vehicle._number(nose)} mm" in said
    assert len({s[2] for s in steps}) == 1
    # The clicked nose lies 91 mm behind the one in the plan, and nobody measured the tunnel.
    shown = {c["id"] for c in report["concerns"]}
    assert {"assumed-tunnel_half_width", "moved-side-nose", "moved-plan-nose"} <= shown
    assert vehicle.summary(report)["concerns"] == report["concerns"]


def clicked_sedan(**changes):
    """A project whose body once got lost: the solid read back as invalid, and nothing said so."""
    data = json.loads((FIXTURES / "invented-project.json").read_text("utf-8"))
    lines = [
        Outline(outline_id=uuid5(SPACE, o["slug"]), **o | changes.get(o["slug"], {}))
        for o in data["outlines"]
    ]
    spec = VehicleSpec.model_validate(data["specification"])
    return vehicle.project_blueprint(spec, lines, "clicked-sedan")


def test_clicked_sedan_says_before_the_build_what_it_lacks():
    check = vehicle.quick_check(clicked_sedan(), plan=True)
    assert check.missing == check.left_out == []
    guessed = " ".join(i.sentence for i in check.assumptions)
    assert "Roof width" not in guessed  # A section through the cabin shows it.
    assert "Belt height: 951.611 mm. Measured on the lower edge" in guessed
    [conflict] = check.conflicts
    assert "the section is used" in conflict.sentence
    line = {"closed": False, "corners": [0, 1, 2]}
    line["points"] = [[894.5, 301.8], [874.5, 901.8], [437.0, 1354.2]]
    check = vehicle.quick_check(clicked_sedan(**{"front-door-line": line}))
    assert [i.code for i in check.left_out] == ["panel_left_out"]


@pytest.mark.cad
def test_body_of_the_clicked_sedan_is_a_valid_solid(tmp_path):
    pytest.importorskip("build123d")
    recipe = load_recipe(builder.plan(clicked_sedan()).recipes["body"])
    assert builder.run_recipe(recipe, tmp_path / "body", timeout_s=900)
