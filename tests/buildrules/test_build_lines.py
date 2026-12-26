"""Seams, edges, the panel below the windshield and its ledge, on invented parts."""

import hashlib
import importlib.util
import math
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ves.buildrules.book import Book, accept
from ves.buildrules.check import check_build
from ves.buildrules.kernel import (
    _smooth,
    along,
    bends,
    flush_seam,
    seam_width,
    smooth_edge,
    stretches,
)
from ves.buildrules.report import Finding, covers, said
from ves.buildrules.rules import public_rules
from ves.buildrules.subject import Edge, Ledge, Seam, Slope, Subject, SubjectPart

kernel = pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)


def check(folder, shapes, *places, rules=None, monkeypatch=None):
    if rules:
        monkeypatch.setattr("ves.buildrules.check.present", lambda book: rules)
    return {r.rule_id: r for r in check_report(folder, shapes, *places).results}


def wrong_ones(report, rule_id):
    result = next(r for r in report.results if r.rule_id == rule_id)
    return [f for f in result.findings if f.status == "not_met"]


def check_report(folder, shapes, *places, book=None):
    from build123d import export_brep

    parts = []
    for name, shape in shapes.items():
        export_brep(shape, folder / f"{name}.brep")
        digest = "sha256:" + hashlib.sha256((folder / f"{name}.brep").read_bytes()).hexdigest()
        parts.append(SubjectPart(name=name, role="body", file=f"{name}.brep", sha256=digest))
    return check_build(Subject(vehicle="test-car", parts=parts, places=places), folder, book)


def with_limits(rule_id, **limits):
    rule = next(r for r in public_rules() if r.rule_id == rule_id)
    return [rule.model_copy(update={"check": rule.check.model_copy(update=limits)})]


def lid_in_plate(gap=3.0, shift=0.0, wave=0.0):
    """A lid of 300 x 200 mm with round corners in a plate. A wave stands along its rear edge."""
    from build123d import Face, Plane, Pos, Rectangle, RectangleRounded, Spline, Wire, extrude

    def side(far):
        if not wave:
            return RectangleRounded(300 + 2 * far, 200 + 2 * far, 40 + far)
        points = []
        for i in range(240):
            a = 2 * math.pi * i / 240
            off = far + (0 if far else wave * math.sin(24 * a))
            points.append(((150 + off) * math.cos(a), (100 + off) * math.sin(a), 0))
        return Face(Wire([Spline(*points, periodic=True)]))

    down = Plane.XY.offset(-20)
    lid = extrude(down * side(0), 20).solid()
    hole = Pos(shift, 0, 0) * extrude(down * side(gap), 20)
    plate = extrude(down * Rectangle(500, 400), 20) - hole
    return {"lid": lid, "plate": plate.solids()[0]}


SKIN = {
    "minimum_mm": (-200, -200, -0.5), "maximum_mm": (200, 200, 0.5), "facing": (0, 0, 1),
    "expected_count": 1,
}  # fmt: skip
SEAM = Seam(name="lid", source="test", parts=["lid", "plate"], skin=SKIN, depth_mm=5)


@pytest.mark.cad
@kernel
def test_the_width_of_a_seam(tmp_path):
    good = check(tmp_path, lid_in_plate(), SEAM)
    assert (good["S1"].status, good["S2"].status) == ("met", "met")
    assert [f.value for f in good["S1"].findings] == pytest.approx([3, 3], abs=0.02)
    inside = check(tmp_path, lid_in_plate(shift=0.45), SEAM)["S1"]
    assert inside.status == "met"
    wrong = check(tmp_path, lid_in_plate(shift=0.8), SEAM)["S1"]
    small, large = wrong.findings
    assert (small.status, small.worse, small.limit) == ("not_met", "lower", 2.5)
    assert (large.status, large.worse, large.limit) == ("not_met", "higher", 3.5)
    assert (small.value, large.value) == (
        pytest.approx(2.2, abs=0.02),
        pytest.approx(3.8, abs=0.02),
    )
    assert small.at_mm[0] == pytest.approx(-150, abs=1)


@pytest.mark.cad
@kernel
def test_an_edge_with_waves_or_corners_is_not_smooth(tmp_path):
    # A wave has to bend more than the lid itself, or the edge never dips in.
    assert check(tmp_path, lid_in_plate(wave=0.1), SEAM)["S2"].status == "met"
    wavy = check(tmp_path, lid_in_plate(wave=0.8), SEAM)["S2"]
    dent = next(f for f in wavy.findings if f.unit == "mm")
    assert dent.status == "not_met" and 0.3 < dent.value < 1.6
    corners = SEAM.model_copy(update={"corners": 4})
    found = check(tmp_path, lid_in_plate(), corners)["S2"]
    assert found.status == "not_met"
    assert "0 sharp corners; the design has 4" in found.findings[-1].reason


@pytest.mark.cad
@kernel
def test_a_seam_that_cannot_be_measured_says_so(tmp_path):
    from build123d import Box, Pos

    parts = lid_in_plate()
    parts["plate"] = (parts["plate"] - Pos(-250, 0, 0) * Box(200, 500, 100)).solids()[0]
    found = check(tmp_path, parts, SEAM)["S1"]
    assert found.status == "not_checked"
    assert any("no other part lies beside" in (f.reason or "") for f in found.findings)
    two = SEAM.model_copy(update={"skin": SEAM.skin.model_copy(update={"expected_count": 2})})
    found = check(tmp_path, parts, two)
    for rule in ("S1", "S2"):
        assert "Selected 1 faces; expected 2" in found[rule].findings[0].reason


def roof(change=lambda y: 0.0):
    """Its front edge lies near X = 0 and bends forward in the middle by 40 mm."""
    from build123d import Face, Plane, Polyline, Spline, Wire, extrude

    points = [(-40 * (y / 600) ** 2 + change(y), y, 0) for y in range(-600, 601, 20)]
    front = Spline(*points)
    back = Polyline(points[-1], (-400, 600, 0), (-400, -600, 0), points[0])
    return {"roof": extrude(Plane.XY.offset(1200) * Face(Wire([front, *back.edges()])), 1).solid()}


EDGE = Edge(name="roof", source="test", parts=["roof"], guide=[(-30, -580), (5, 0), (-30, 580)],
            toward=(-1, 0))  # fmt: skip


@pytest.mark.cad
@kernel
def test_the_front_edge_of_the_roof_bends_one_way(tmp_path):
    good = check(tmp_path, roof(), EDGE)["B5"]
    assert good.status == "met", good
    # A shallow dip in the middle, 200 mm long and 2 mm deep.
    dip = check(tmp_path, roof(lambda y: -2 * math.exp(-((y / 60) ** 2))), EDGE)["B5"]
    dent = next(f for f in dip.findings if f.unit == "mm")
    assert dent.status == "not_met" and dent.value > 0.3
    assert abs(dent.at_mm[1]) < 120 and dent.at_mm[2] == pytest.approx(1201, abs=0.01)
    far = EDGE.model_copy(update={"guide": [(300, -580), (300, 580)]})
    lost = check(tmp_path, roof(), far)["B5"].findings[0]
    assert (lost.status, "No edge within 30 mm" in lost.reason) == ("not_checked", True)


def panel(points):
    """A sheet of 1 mm through these X and Z, 1000 mm wide."""
    from build123d import Face, Polyline, extrude

    line = [(x, z) for x, z in points] + [(x, z - 1) for x, z in reversed(points)]
    face = Face(Polyline(*[(x, 0, z) for x, z in line], close=True).wire())
    return {"panel": extrude(face, 500, dir=(0, 1, 0), both=True).solid()}


SLOPE = Slope(name="cowl", source="test", parts=["panel"],
              lines=[((1, y), (99, y)) for y in (-400, 0, 400)])  # fmt: skip


@pytest.mark.cad
@kernel
def test_the_panel_below_the_windshield_falls_all_the_way(tmp_path, monkeypatch):
    straight = panel([(0, 900), (100, 800)])
    found = check(tmp_path, straight, SLOPE)["B3"]
    fall, length, angle = found.findings
    assert (found.status, fall.status) == ("not_checked", "met")
    assert length.value == pytest.approx(98 * math.sqrt(2), abs=0.1)
    assert angle.value == pytest.approx(45, abs=0.1)
    assert "No limit is decided" in length.reason and "No limit is decided" in angle.reason
    found = check(tmp_path, panel([(0, 900), (60, 840), (80, 846), (100, 800)]), SLOPE)["B3"]
    assert found.status == "not_met"
    assert found.findings[0].value == pytest.approx(6, abs=0.7)
    assert found.findings[0].at_mm[0] == pytest.approx(80, abs=2)
    rules = with_limits("B3", longest_mm=150, flattest_degrees=30)
    kept = check(tmp_path, straight, SLOPE, rules=rules, monkeypatch=monkeypatch)["B3"]
    assert kept.status == "met"
    flat = panel([(0, 900), (40, 860), (70, 859), (100, 800)])
    broken = check(tmp_path, flat, SLOPE, rules=rules, monkeypatch=monkeypatch)["B3"]
    assert [f.status for f in broken.findings] == ["met", "met", "not_met"]
    short = panel([(0, 900), (50, 850)])
    assert "does not reach" in check(tmp_path, short, SLOPE)["B3"].findings[0].reason


@pytest.mark.cad
@kernel
def test_the_width_of_the_ledge(tmp_path, monkeypatch):
    # The opening ends at X = 0. A ledge 25 mm wide follows, then the skin 8 mm higher.
    shape = panel([(0, 800), (25, 800), (25.5, 808), (200, 808)])
    ledge = Ledge(name="glass", source="test", parts=["panel"], down=(0, 0, -1),
                  cuts=[((-20, y, 805), (1, 0, 0)) for y in (-300, 0, 300)])  # fmt: skip
    found = check(tmp_path, shape, ledge)["B4"]
    assert found.status == "not_checked"
    assert found.findings[0].value == pytest.approx(25, abs=0.6)
    assert found.findings[0].at_mm == pytest.approx((0, -300, 800), abs=0.6)
    for limit, status in ((26, "met"), (24, "not_met")):
        rules = with_limits("B4", widest_mm=limit)
        made = check(tmp_path, shape, ledge, rules=rules, monkeypatch=monkeypatch)["B4"]
        assert made.status == status
    monkeypatch.undo()
    inside = ledge.model_copy(update={"cuts": [((5, 0, 805), (1, 0, 0))]})
    found = check(tmp_path, shape, inside)["B4"].findings
    assert len(found) == 1 and "1 of 1 cuts" in found[0].reason


def curve(change=lambda y: 0.0):
    return [(-40 * (y / 600) ** 2 + change(y), y) for y in (i / 2 for i in range(-1200, 1201))]


def test_bends_and_kinks_of_a_line():
    dents, kinks = bends(curve())
    assert all(d[0] < 1e-6 for d in dents) and max(kinks)[0] < 0.01
    dents, _ = bends(curve(lambda y: 0.3 * math.sin(y / 20)))
    assert 0.1 < max(dents)[0] < 0.3  # The line itself takes away some of the wave.
    # A sharp bend of one degree at Y = 101, between two places.
    _, kinks = bends(curve(lambda y: -math.tan(math.radians(1)) * max(0, y - 101)))
    kink = max(kinks)
    assert kink[0] == pytest.approx(1, abs=0.05)
    assert kink[1][1] == pytest.approx(101, abs=2.1)


def test_places_along_a_line():
    assert along([(0, 0), (10, 0)], 5) == [(0, 0), (5, 0), (10, 0)]
    assert along([(0, 0), (4, 0), (4, 6)], 5) == [(0, 0), (4, 1), (4, 6)]


def test_places_need_directions_and_lengths():
    common = {"name": "a", "source": "t", "parts": ["b"]}
    with pytest.raises(ValueError, match="toward needs"):
        Edge(**common, guide=[(0, 0), (1, 0)], toward=(0, 0))
    with pytest.raises(ValueError, match="needs a length"):
        Slope(**common, lines=[((0, 0), (0, 0.5))])
    with pytest.raises(ValueError, match="needs a direction"):
        Ledge(**common, cuts=[((0, 0, 0), (0, 0, 0))], down=(0, 0, -1))


def lid_with_steps(first, second):
    """The gap is wider by these on two stretches of 60 mm of the edge at Y = 100."""
    from build123d import Box, Pos

    parts = lid_in_plate()
    for x, more in ((-70, first), (70, second)):
        if more:
            parts["plate"] -= Pos(x, 103 + more / 2 - 1, -10) * Box(60, more + 2, 20)
    return parts | {"plate": parts["plate"].solids()[0]}


@pytest.mark.cad
@kernel
def test_each_wide_place_of_a_seam_is_named(tmp_path):
    before = check_report(tmp_path, lid_with_steps(2, 0), SEAM)
    (old,) = wrong_ones(before, "S1")
    assert (old.value, old.length_mm) == (pytest.approx(5, abs=0.02), pytest.approx(60, abs=5))
    book, _ = accept(
        Book(), "person", rule_id="S1", rule_version=1, vehicle="test-car", reason="Known",
        decided_by="owner", on=date(2026, 12, 24), deviation_id=uuid4(),
        **said(old, before.parts),
    )  # fmt: skip
    after = check_report(tmp_path, lid_with_steps(1.5, 1.2), SEAM, book=book)
    known, new = wrong_ones(after, "S1")
    assert known.accepted and known.value == pytest.approx(4.5, abs=0.02)
    assert new.accepted is None and new.value == pytest.approx(4.2, abs=0.02)
    assert 40 <= new.at_mm[0] <= 100


def test_a_longer_fault_is_not_the_accepted_one():
    fault = {"status": "not_met", "value": 4.0, "unit": "mm", "limit": 3.5, "at_mm": (0, 0, 0)}
    rule = next(r for r in public_rules() if r.rule_id == "S1")
    old = Finding(**fault, length_mm=100)
    _, known = accept(
        Book(), "person", rule_id="S1", rule_version=1, vehicle="test-car", reason="Known",
        decided_by="owner", on=date(2026, 12, 24), deviation_id=uuid4(), **said(old, []),
    )  # fmt: skip
    assert covers(known, rule, Finding(**fault, length_mm=140), [])
    assert not covers(known, rule, Finding(**fault, length_mm=160), [])
    assert not covers(known, rule, Finding(**fault), [])


def test_an_accepted_stretch_stays_accepted_when_its_worst_place_jumps():
    fault = {"status": "not_met", "value": 3.8, "unit": "mm", "limit": 3.5, "length_mm": 900}
    rule = next(r for r in public_rules() if r.rule_id == "S1")
    old = Finding(**fault, at_mm=(0, 0, 0), middle_mm=(400, 0, 0))
    _, known = accept(
        Book(), "person", rule_id="S1", rule_version=1, vehicle="test-car", reason="Known",
        decided_by="owner", on=date(2026, 12, 24), deviation_id=uuid4(), **said(old, []),
    )  # fmt: skip
    assert covers(known, rule, Finding(**fault, at_mm=(800, 0, 0), middle_mm=(410, 0, 0)), [])
    assert not covers(known, rule, Finding(**fault, at_mm=(0, 0, 0), middle_mm=(500, 0, 0)), [])


def test_stretches_of_a_closed_line():
    assert stretches([True, False, True, True, False, True]) == [[2, 3], [5, 0]]
    assert stretches([True, True]) == [[0, 1]]
    assert stretches([False, False]) == stretches([]) == []


def test_every_place_with_a_dent_is_named():
    check = {"dent_mm": 0.05, "kink_degrees": 0.5}
    dents = [(0.2, (0, 0, 0)), (0.1, (30, 0, 0)), (0.1, (200, 0, 0)), (0.01, (400, 0, 0))]
    found = _smooth(dents, [(0.1, (0, 0, 0))], check, 2.0)
    assert [(f["status"], f["value"]) for f in found] == [
        ("not_met", 0.2),
        ("not_met", 0.1),
        ("met", 0.1),
    ]


def test_the_worst_place_belongs_to_its_own_stretch():
    class Stand:
        wrong: dict = {}  # noqa: RUF012

    known = {"value": 3.0, "at_mm": (30, 0, 0)}, {"value": 4.0, "at_mm": (1.5, 0, 0)}
    parts = Stand()
    line = {"spacing_mm": 2.0, "faults": [], "points": 50}
    line |= {"gap_smallest": known[0], "gap_largest": known[1]}
    # An edge of 100 mm. One stretch runs across its start.
    wide = [at < 10 or at > 90 or 40 < at < 60 for at in range(1, 100, 2)]
    places = [
        {"at_mm": (2 * i + 1, 0, 0), "length_mm": 2.0, "gap_mm": 4.0 if w else 3.0}
        for i, w in enumerate(wide)
    ]
    parts.seams = {"s": {"line": line, "places": places, "kinks": [], "dents": []}}
    check = {"gap_mm": 3.0, "tolerance_mm": 0.5}
    found = seam_width(parts, ["a"], check, [{"name": "s", "parts": ["a", "b"]}])
    across, middle = sorted(
        (f for f in found if f["status"] == "not_met"), key=lambda f: f["at_mm"]
    )
    assert across["at_mm"] == (1.5, 0, 0) and across["length_mm"] == pytest.approx(20)
    assert middle["length_mm"] == pytest.approx(20) and 48 < middle["middle_mm"][0] < 52
    assert not 10 < across["middle_mm"][0] < 90


@pytest.mark.cad
@kernel
@pytest.mark.parametrize("deep, status", [(0, "met"), (0.3, "not_met")])
def test_an_edge_on_a_curved_skin_is_seen_along_its_wall(tmp_path, deep, status):
    from build123d import Axis, Face, Plane, Polyline, Pos, Rectangle, Sphere, Spline, Wire, extrude

    def cut(more):
        flat = Plane.XZ * Pos(525, 425) * Rectangle(250 + more, 250 + more)
        return extrude(flat, -2000)

    def outline():
        """A square whose edge at X = 650 dips in by `deep`, over 120 mm around Z = 425."""
        if not deep:
            return cut(0)
        heights = [365 + 120 * i / 40 for i in range(41)]
        dip = [(650 - deep / 2 * (1 + math.cos(math.pi * (z - 425) / 60)), z) for z in heights]
        edge = Spline(*dip, tangents=((0, 1), (0, 1)))
        rest = Polyline((650, 485), (650, 550), (400, 550), (400, 300), (650, 300), (650, 365))
        return extrude(Plane.XZ * Face(Wire([edge, *rest.edges()])), -2000)

    shell = Sphere(1500) - Sphere(1480)
    door = (shell & outline()).solids().sort_by(Axis.Y)[-1]
    body = ((shell & cut(300)) - cut(6)).solids().sort_by(Axis.Y)[-1]
    skin = {
        "minimum_mm": (390, 1200, 290), "maximum_mm": (660, 1500, 560), "facing": (0, 1, 0),
        "expected_count": 1,
    }  # fmt: skip
    seam = Seam(
        name="door", source="test", parts=["door", "body"], skin=skin, depth_mm=5, corners=4
    )
    found = check(tmp_path, {"door": door, "body": body}, seam)["S2"]
    assert found.status == status, found.findings
    dent = next(f for f in found.findings if f.unit == "mm")
    assert dent.value == pytest.approx(0.14 if deep else 0, abs=0.05)


@pytest.mark.parametrize("facet", [4, 6, 8, 10])
def test_an_edge_of_short_straight_pieces_has_kinks(facet):
    size = facet / 300
    corners = [(300 * math.cos(i * size), 300 * math.sin(i * size)) for i in range(40)]
    _, kinks = bends(along(corners, 0.5))
    assert max(kinks)[0] == pytest.approx(math.degrees(size), rel=0.1)
    smooth = [(300 * math.cos(i / 600), 300 * math.sin(i / 600)) for i in range(600)]
    assert max(bends(smooth)[1])[0] < 0.01


@pytest.mark.cad
@kernel
def test_a_lower_panel_is_not_the_ledge(tmp_path):
    shape = panel([(0, 800), (25, 800), (25.5, 808), (200, 808)])
    shape["lower"] = panel([(-10, 740), (200, 740)])["panel"]
    ledge = Ledge(name="glass", source="test", parts=["panel", "lower"], down=(0, 0, -1),
                  cuts=[((-20, 0, 805), (1, 0, 0))])  # fmt: skip
    assert check(tmp_path, shape, ledge)["B4"].findings[0].value == pytest.approx(25, abs=0.6)


def test_a_dent_without_a_wall_is_not_checked():
    class Stand:
        wrong: dict = {}  # noqa: RUF012

    def dent(value, x, no_wall, kind="dent"):
        return {"value": value, "at_mm": (x, 0, 0), "no_wall": no_wall, "kind": kind}

    dents = [dent(0.2, 0, True), dent(0.01, 200, True), dent(0.3, 400, False)]
    dents += [dent(9, 600, False, "long_curve"), dent(9, 800, False, "inward_bend")]
    dents[-1] |= {"turn_within_300_degrees": 45}
    parts = Stand()
    parts.seams = {"s": {"line": {"faults": [], "length_mm": 1000}, "kinks": [], "dents": dents}}
    check = {"dent_mm": 0.05, "kink_degrees": 0.5}
    place = {"name": "s", "parts": ["a", "b"], "inward_bends": 1}
    found = smooth_edge(parts, ["a"], check, [place])
    assert [(f["status"], f["value"]) for f in found] == [
        ("not_met", 0.3), ("met", 0.0), ("not_checked", 0.2),
    ]  # fmt: skip
    assert "no wall" in found[-1]["reason"]


def test_a_fault_that_no_rule_knows_is_a_doubt():
    class Stand:
        wrong: dict = {}  # noqa: RUF012

    def fault(kind, value=0.2):
        return {"kind": kind, "count": 3, "value": value, "limit": 0.05, "at_mm": (7, 0, 0)}

    def found(measured, faults, dents=()):
        parts = Stand()
        line = {
            "faults": faults,
            "points": 9,
            "length_mm": 90,
            "gap_smallest": None,
            "gap_largest": None,
        }
        parts.seams = {"s": {"line": line, "places": [], "kinks": [], "dents": list(dents)}}
        check = {"dent_mm": 0.05, "kink_degrees": 0.5, "gap_mm": 3, "tolerance_mm": 0.5}
        made = measured(parts, ["a"], check, [{"name": "s", "parts": ["a", "b"]}])
        return [f for f in made if f["status"] != "met"]

    for measured in (seam_width, smooth_edge):
        (doubt,) = found(measured, [fault("new_kind")])
        assert (doubt["status"], doubt["at_mm"]) == ("not_checked", (7, 0, 0))
        assert "new_kind" in doubt["reason"]
        (doubt,) = found(measured, [], [fault("new_dent") | {"no_wall": False}])
        assert doubt["status"] == "not_checked" and "new_dent" in doubt["reason"]
        assert found(measured, [fault("dent"), fault("kink")]) == []  # Seen in the lists instead.
    (uneven,) = found(smooth_edge, [fault("uneven_round")])
    assert (uneven["status"], uneven["value"], uneven["limit"]) == ("not_met", 0.2, 0.05)
    assert uneven["at_mm"] == (7, 0, 0) and uneven["unit"] == "mm"
    assert found(seam_width, [fault("uneven_round")]) == []


def test_every_fault_of_the_measurement_has_a_rule():
    from typing import get_args

    from ves.buildrules.kernel import NOT_MEASURED, NOT_SMOOTH, OF_OTHERS
    from ves.cad.fit import LineFault

    kinds = set(get_args(LineFault.model_fields["kind"].annotation))
    assert kinds <= {*NOT_MEASURED, *NOT_SMOOTH, *OF_OTHERS}


def test_a_round_that_could_not_be_read_is_a_doubt_except_at_a_corner():
    class Stand:
        wrong: dict = {}  # noqa: RUF012

    def found(unread, usual=2.0, rounds=(), corner=None):
        parts = Stand()
        corners = [{"kind": "corner", "value": 90, "at_mm": (corner, 0, 0)}]
        worst = max(rounds, key=lambda r: r["value"], default=None)
        faults = [worst | {"count": len(rounds), "limit": 0.05}] if worst else []
        parts.seams = {"s": {
            "line": {"faults": faults, "round_mm": usual, "length_mm": 1000},
            "kinks": corners if corner is not None else [], "dents": [],
            "rounds": list(rounds), "unread_rounds": [
                {"at_mm": (i, 0, 0), "length_mm": length, "points": length // 2, "reason": reason}
                for i, (reason, length) in enumerate(unread)
            ],
        }}  # fmt: skip
        check = {"dent_mm": 0.05, "kink_degrees": 0.5}
        made = smooth_edge(parts, ["a"], check, [{"name": "s", "parts": ["a", "b"]}])
        return [(f["status"], f["at_mm"][0], f["reason"]) for f in made if f.get("reason")]

    for reason in ("no_wall", "unclear", "sharp", "crease", "something new"):
        (one,) = found([(reason, 8), (reason, 30)])
        assert one[:2] == ("not_checked", 1) and "along 38 mm" in one[2]
    assert found([("sharp", 900)], usual=0) == []
    assert "no change to the design" in found([("crease", 8)])[0][2]
    # A single place is a doubt too, unless it lies right at a sharp corner.
    assert [f[0] for f in found([("no_wall", 2)], usual=0)] == ["not_checked"]
    assert [f[0] for f in found([("no_wall", 2)], usual=0, corner=1.9)] == ["met"]
    (one,) = found([("unclear", 2)], corner=0)
    assert one[0] == "met" and "sharp corner" in one[2]
    assert [f[0] for f in found([("no_wall", 2)], corner=2.5)] == ["not_checked"]
    assert [f[0] for f in found([("no_wall", 4)], corner=0)] == ["not_checked"]
    assert [f[0] for f in found([("sharp", 2)], corner=0)] == ["not_checked"]
    assert [f[0] for f in found([("unclear", 900)], usual=None)] == ["not_checked"]

    uneven = {"kind": "uneven_round"}
    rounds = [uneven | {"value": v, "at_mm": (x, 0, 0)} for v, x in ((0.4, 0), (0.1, 500))]
    assert [f[:2] for f in found([], rounds=rounds)] == [("not_met", 0), ("not_met", 500)]


@pytest.mark.cad
@kernel
def test_both_sides_of_a_seam_have_the_same_height_and_slope(tmp_path):
    from build123d import Pos, Rot

    def found(move):
        parts = lid_in_plate()
        parts["plate"] = (move * parts["plate"]).solid()
        return check(tmp_path, parts, SEAM)["S7"]

    good = found(Pos(0, 0, 0))
    assert good.status == "met"
    assert [(f.value, f.unit, f.limit) for f in good.findings] == [
        (pytest.approx(0, abs=1e-3), "mm", 0.5), (pytest.approx(0, abs=1e-3), "degrees", 1),
    ]  # fmt: skip
    assert found(Pos(0, 0, -0.45)).status == "met"
    for up, word in ((0.6, "higher"), (-0.6, "lower")):
        (step,) = [f for f in found(Pos(0, 0, up)).findings if f.status == "not_met"]
        assert (step.value, step.unit) == (pytest.approx(0.6, abs=1e-3), "mm")
        assert word in step.reason and step.length_mm > 900  # All around the lid.
    # Turned about X: at one long side higher, at the other lower, and too steep at both.
    faults = [f for f in found(Rot(1.2, 0, 0)).findings if f.status == "not_met"]
    steps = [f for f in faults if f.unit == "mm"]
    assert {f.reason.split()[-1] for f in steps} == {"higher", "lower"}
    assert max(f.value for f in steps) == pytest.approx(103 * math.sin(math.radians(1.2)), abs=0.2)
    assert max(f.value for f in faults if f.unit == "degrees") == pytest.approx(1.2, abs=0.05)


def test_a_seam_whose_height_is_unknown_in_places_is_not_flush():
    class Stand:
        wrong: dict = {}  # noqa: RUF012

    def found(steps, slopes, lowest=None, highest=None):
        parts = Stand()
        places = [
            {"flush_mm": a, "slope_degrees": b, "at_mm": (10.0 * i, 0, 0), "length_mm": 10.0}
            for i, (a, b) in enumerate(zip(steps, slopes, strict=True))
        ]
        line = {"faults": [], "spacing_mm": 10, "flush_lowest": lowest, "flush_highest": highest}
        parts.seams = {"s": {"line": line, "places": places, "kinks": [], "dents": []}}
        limits = {"step_mm": 0.5, "slope_degrees": 1}
        return flush_seam(parts, ["a"], limits, [{"name": "s", "parts": ["a", "b"]}])

    doubt, *rest = found([0, None, 0], [0, None, 0])
    assert (doubt["status"], doubt["at_mm"]) == ("not_checked", (10, 0, 0))
    assert "along 10 mm" in doubt["reason"] and [f["status"] for f in rest] == ["met", "met"]
    assert [f["status"] for f in found([None] * 3, [None] * 3)] == ["not_checked"]
    # The worst place between two measured ones counts alone, or for its own stretch.
    peak = {"value": 0.7, "at_mm": (11, 0, 0)}
    (alone, _) = found([0, 0.4, 0, 0], [0] * 4, highest=peak)
    assert (alone["status"], alone["value"], alone["length_mm"]) == ("not_met", 0.7, 10)
    (joined, _) = found([0, 0.6, 0.6, 0], [0] * 4, highest=peak)
    assert (joined["value"], joined["length_mm"]) == (0.7, 20)
    both = found([0, 0.6, -0.8, 0], [0, 0, 0, 0])
    assert [f["value"] for f in both] == [0.8, 0.6, 0]
    assert "lower" in both[0]["reason"] and "higher" in both[1]["reason"]


def test_an_edge_that_was_measured_in_part_meets_no_rule(monkeypatch):
    from ves.buildrules import kernel

    worst = {"value": 3.0, "at_mm": (0, 0, 0)}
    line = {"faults": [], "points": 9, "length_mm": 90, "spacing_mm": 2, "round_mm": 0}
    line |= {"deepest_dent": None, "sharpest_kink": None}
    line |= {"gap_smallest": worst, "gap_largest": worst}
    line |= {"flush_lowest": worst | {"value": 0.0}, "flush_highest": worst | {"value": 0.0}}
    one = {"at_mm": (0, 0, 0), "length_mm": 2, "gap_mm": 3.0, "flush_mm": 0, "slope_degrees": 0}
    one |= {"up": (0, 0, 1), "out": (0, 1, 0), "middle_mm": (0, 1.5, -1)}
    place = {"name": "s", "parts": ["a", "b"], "depth_mm": 1}
    checks = (
        (kernel.seam_width, {"gap_mm": 3, "tolerance_mm": 0.5}),
        (smooth_edge, {"dent_mm": 0.05, "kink_degrees": 0.5}),
        (kernel.flush_seam, {"step_mm": 0.5, "slope_degrees": 1}),
        (kernel.seam_depth, {"clear_mm": 16, "may_fill": []}),
    )
    for share, expected in (
        (1.0, []),
        (0.992, []),
        (0.01, ["not_checked"]),
        (math.nan, ["not_checked"]),
    ):
        outline = {"read_mm": 90 * share, "expected_mm": 90, "share": share}
        seen = {"line": line, "places": [one], "kinks": [], "dents": [], "outline": outline}
        for measured, check in checks:
            parts = SimpleNamespace(wrong={}, seams={"s": seen}, roles={}, shapes={})
            made = measured(parts, ["a"], check, [place])
            found = [f for f in made if f["status"] != "met"]
            assert [f["status"] for f in found] == expected
            assert all("mm of the edge were measured" in f["reason"] for f in found)


def creased_pair(bend=12, angle=90, step=0.0):
    """A door in a body, from one sheet whose crease meets the long side of the door at (0, 100).

    With a step a strip of the body, 8 mm long and beside the crease, lies lower by as much.
    """
    from build123d import (
        Box,
        Plane,
        Polyline,
        Pos,
        RectangleRounded,
        Rot,
        SortBy,
        extrude,
        make_face,
    )  # fmt: skip

    side = 700
    top = [(-side, -side * math.tan(math.radians(bend / 2))), (0, 0)]
    top.append((side, top[0][1]))

    def swept(outline):
        face = make_face(Polyline(*outline, close=True))
        return Pos(0, 100, 0) * Rot(0, 0, angle - 90) * extrude(Plane.XZ * face, side, both=True)

    sheet = swept([*top, *((x, z - 15) for x, z in reversed(top))])

    def cut(more):
        outline = RectangleRounded(300 + 2 * more, 200 + 2 * more, 40 + more)
        return extrude(outline, 300, both=True)

    body = sheet - cut(3)
    if step:
        above = swept([*((x, z - step) for x, z in top), (side, 200), (-side, 200)])
        body -= above & Pos(3, 123, 0) * Box(8, 40, 400)
    return {
        "door": (sheet & cut(0)).solid(),
        "body": body.solids().sort_by(SortBy.VOLUME)[-1],
    }


EVERYWHERE = {"minimum_mm": (-1e3,) * 3, "maximum_mm": (1e3,) * 3, "within_degrees": 30}


@pytest.mark.cad
@kernel
@pytest.mark.parametrize("bend, angle", [(12, 30), (25, 45), (12, 90)])
def test_a_step_beside_a_crease_is_found_and_a_crease_alone_is_none(tmp_path, bend, angle):
    skin = EVERYWHERE | {"facing": (0, 0, 1), "expected_count": 2}
    seam = Seam(name="door", source="test", parts=["door", "body"], skin=skin, depth_mm=5)
    good = check(tmp_path, creased_pair(bend, angle), seam)
    assert [good[rule].status for rule in ("S1", "S2", "S7")] == ["met"] * 3
    found = check(tmp_path, creased_pair(bend, angle, step=1.5), seam)["S7"]
    worst = found.findings[0]
    assert (found.status, worst.unit) == ("not_met", "mm")
    assert worst.value == pytest.approx(1.5, abs=0.15) and "lower" in worst.reason
    assert math.dist(worst.at_mm[:2], (3, 100)) < 15


@pytest.mark.cad
@kernel
@pytest.mark.parametrize("bend, angle", [(12, 30), (40, 60)])
def test_a_gap_and_a_bite_are_found_on_a_creased_door(tmp_path, bend, angle):
    from build123d import Box, Cylinder, Pos

    skin = EVERYWHERE | {"facing": (0, 0, 1), "expected_count": 2}
    seam = Seam(name="door", source="test", parts=["door", "body"], skin=skin, depth_mm=5)
    # The long side with the crease a millimetre too low, and a flat bite of 0.6 mm in the other.
    for less, rule, gap in (
        (Pos(0, 149, 0) * Box(900, 100, 900), "S1", 4.0),
        (Pos(60, -159.4, 0) * Cylinder(60, 400), "S2", 3.6),
    ):
        made = creased_pair(bend, angle)
        made["door"] = max((made["door"] - less).solids(), key=lambda s: s.volume)
        found = check(tmp_path, made, seam)
        assert found[rule].status == "not_met"
        worst = max(f.value for f in found["S1"].findings if f.unit == "mm")
        assert worst == pytest.approx(gap, abs=0.02)


@pytest.mark.cad
@kernel
@pytest.mark.parametrize("lean", [0, 40])
def test_an_uneven_round_is_found_and_a_leaning_skin_is_none(tmp_path, lean):
    from build123d import Box, Cylinder, Pos, RectangleRounded, Rot, SortBy, extrude

    turn, angle = Rot(lean, 0, 0), math.radians(lean)
    up = (0, -math.sin(angle), math.cos(angle))

    def cut(more):
        outline = RectangleRounded(300 + 2 * more, 200 + 2 * more, 40 + more)
        return extrude(outline, 500, both=True)

    sheet = turn * Box(1200, 1200, 15)
    body = (sheet - cut(3)).solids().sort_by(SortBy.VOLUME)[-1]
    door = (sheet & cut(0)).solid()
    skins = [
        f for f in door.faces() if sum(a * b for a, b in zip(f.normal_at(), up, strict=True)) > 0.99
    ]
    door = door.fillet(2, max(skins, key=lambda f: f.center().Z).edges()).solid()
    # A hollow in the round alone. Its floor looks up as well, so there are two faces.
    hollow = Pos(150 - 0.5 + 40, 0, 7.5 / math.cos(angle)) * turn * Cylinder(40, 4)
    for made, count in ((door, 1), ((door - hollow).solid(), 2)):
        # At this lean a round looks as little as 25 degrees away from the skin.
        skin = EVERYWHERE | {"facing": up, "within_degrees": 20, "expected_count": count}
        seam = Seam(name="door", source="test", parts=["door", "body"], skin=skin, depth_mm=5)
        found = check(tmp_path, {"door": made, "body": body}, seam)["S2"]
        if count == 1:
            assert found.status == "met"
    (uneven,) = [f for f in found.findings if f.status == "not_met"]
    assert uneven.value == pytest.approx(0.44, abs=0.03) and "uneven" in uneven.reason
    assert uneven.at_mm[0] == pytest.approx(149, abs=2)


@pytest.mark.parametrize(
    ("bends", "drawn", "status"),
    [
        ([], 0, None),
        ([12], 1, None),
        ([45], 1, None),  # A wheel arch.
        ([], 1, "not_met"),  # A wheel arch that is missing.
        ([12], 0, "not_met"),  # One that nobody drew.
        ([12, 5], 0, "not_met"),
        ([5], 0, None),  # The rear edge of a hood: 22 degrees over 1.5 m.
        ([5], 1, "not_met"),  # It is no bend, so the drawn one is missing.
        ([10.3], 0, "not_checked"),  # The plan may have counted 9.8 degrees.
        ([9.8], 1, None),
        ([9.8], 0, "not_checked"),
        ([9.8], 2, "not_met"),
        ([12, 10.3], 1, "not_checked"),
        ([12, 10.3], 2, None),
    ],
)
def test_a_bend_turns_by_ten_degrees_within_300_mm(bends, drawn, status):
    from ves.buildrules.kernel import inward_bends

    dents = [
        {"kind": "inward_bend", "turn_within_300_degrees": turn, "at_mm": (i, 0, 0)}
        for i, turn in enumerate(bends)
    ]
    dents.append({"kind": "long_curve", "turn_within_300_degrees": 3, "at_mm": (9, 0, 0)})
    found = inward_bends({"dents": dents, "line": {"faults": []}}, drawn)
    assert [f["status"] for f in found] == ([status] if status else [])
