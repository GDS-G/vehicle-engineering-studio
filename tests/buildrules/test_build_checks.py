"""Checks on invented parts: one that keeps the rule and one that breaks it by a known amount."""

import hashlib
import importlib.util
from datetime import date
from uuid import uuid4

import pytest

from ves.buildrules import book as books
from ves.buildrules.book import Book, public_rules
from ves.buildrules.check import MOST, check_build, read, shortened
from ves.buildrules.kernel import CHECKS, biggest, by_place, edge_distance, grid, inside
from ves.buildrules.report import CheckedPart, Finding, make_report, said
from ves.buildrules.subject import (
    Edge,
    Joint,
    Ledge,
    MissingPart,
    Opening,
    Pillar,
    Seam,
    Slope,
    Subject,
    SubjectPart,
)

SQUARE = [(0, 0), (100, 0), (100, 100), (0, 100)]
kernel = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


def cad(test):
    for mark in kernel:
        test = mark(test)
    return test


def box(x, y, z):
    """From ranges along X, Y and Z."""
    from build123d import Box, Pos

    middle = [(a + b) / 2 for a, b in (x, y, z)]
    return Pos(*middle) * Box(*(b - a for a, b in (x, y, z)))


def subject(folder, shapes, places=(), kind="brep"):
    """`shapes` holds for each name the role and the shape."""
    from build123d import export_brep, export_step

    parts = []
    for name, (role, shape) in shapes.items():
        file = f"{name}.{kind}"
        (export_brep if kind == "brep" else export_step)(shape, folder / file)
        digest = "sha256:" + hashlib.sha256((folder / file).read_bytes()).hexdigest()
        parts.append(SubjectPart(name=name, role=role, file=file, sha256=digest))
    return Subject(vehicle="test-car", parts=parts, places=list(places))


def results(folder, shapes, places=(), book=None):
    report = check_build(subject(folder, shapes, places), folder, book)
    return {r.rule_id: r for r in report.results}


@cad
def test_overlaps_are_found_and_touching_is_none(tmp_path):
    shapes = {
        "a": ("body", box((0, 100), (0, 100), (0, 100))),
        "touching": ("frame", box((100, 200), (0, 100), (0, 100))),
        "apart": ("frame", box((203, 300), (0, 100), (0, 100))),
    }
    result = results(tmp_path, shapes)["S5"]
    assert result.status == "met"
    shapes["inside"] = ("floor", box((40, 50), (40, 50), (40, 50)))
    shapes["across"] = ("floor", box((190, 210), (0, 10), (0, 10)))
    result = results(tmp_path, shapes)["S5"]
    wrong = {tuple(sorted(f.parts)): f for f in result.findings if f.status == "not_met"}
    volumes = {pair: f.value for pair, f in wrong.items()}
    assert volumes == {
        ("a", "inside"): pytest.approx(1000),
        ("across", "touching"): pytest.approx(1000),
        ("across", "apart"): pytest.approx(700),
    }
    assert wrong["a", "inside"].at_mm == pytest.approx((45, 45, 45), abs=0.01)
    assert result.status == "not_met"


@cad
def test_an_overlap_is_shown_where_it_is(tmp_path):
    """An L whose box holds the other part, so the middle of both boxes is far from the fault."""
    corner = box((0, 500), (0, 20), (0, 20)) + box((0, 20), (0, 500), (0, 20))
    other = box((400, 600), (15, 500), (0, 20))
    shapes = {"corner": ("body", corner), "other": ("frame", other)}
    found = next(f for f in results(tmp_path, shapes)["S5"].findings if f.status == "not_met")
    assert found.value == pytest.approx(100 * 5 * 20)
    assert found.at_mm == pytest.approx((450, 17.5, 10), abs=0.01)


@cad
@pytest.mark.parametrize("high, status", [(3, "met"), (4, "not_met")])
def test_noise_of_the_kernel_is_no_overlap(tmp_path, high, status):
    """9 mm3 are within the 10 of the rule, 12 are not."""
    shapes = {
        "a": ("body", box((0, 100), (0, 100), (0, 100))),
        "b": ("frame", box((99, 200), (0, 3), (0, high))),
    }
    assert results(tmp_path, shapes)["S5"].status == status


@cad
def test_every_part_is_one_closed_solid(tmp_path):
    from build123d import Compound, Shell

    whole = box((0, 100), (0, 100), (0, 100))
    small = box((200, 210), (0, 10), (0, 10))
    shapes = {
        "good": ("body", whole),
        "open": ("frame", Shell(whole.faces()[:5])),
        "two": ("frame", Compound([small, box((220, 230), (0, 9), (0, 9))])),
    }  # fmt: skip
    result = results(tmp_path, shapes)["S6"]
    found = {f.parts[0]: f for f in result.findings}
    assert {n: f.status for n, f in found.items()} == {
        "good": "met", "open": "not_met", "two": "not_met",
    }  # fmt: skip
    assert "0 solids" in found["open"].reason
    assert "2 solids" in found["two"].reason


@cad
def test_nothing_stands_in_the_trunk_opening(tmp_path):
    tub = box((-500, 0), (-400, 400), (0, 500)) - box((-490, -10), (-390, 390), (10, 501))
    lid = box((-490, -10), (-390, 390), (495, 500))
    edge = [(-490, -390), (-10, -390), (-10, 390), (-490, 390)]
    opening = Opening(name="trunk", source="test", outline=edge, free_down_to_mm=100)
    shapes = {"tub": ("body", tub), "lid": ("trunk-lid", lid)}
    result = results(tmp_path, shapes, [opening])["B6"]
    assert (result.status, result.findings[0].value) == ("met", 0)
    shapes["bar"] = ("body", box((-490, -10), (-30, 30), (300, 340)))
    found = results(tmp_path, shapes, [opening])["B6"].findings[0]
    assert (found.status, found.parts) == ("not_met", ["bar"])
    assert found.value == pytest.approx(100 * 60 / 780, abs=3)
    assert found.at_mm[2] == pytest.approx(340, abs=0.01)
    assert abs(found.at_mm[1]) < 30
    low = opening.model_copy(update={"free_down_to_mm": 345})
    assert results(tmp_path, shapes, [low])["B6"].status == "met"


@cad
def test_a_bump_in_the_opening_is_met_although_the_tight_box_cuts_it_off(tmp_path):
    from build123d import Solid, Vector
    from test_build_near import uneven_skin

    skin = uneven_skin(3.3, 25, 2)
    lip = Solid.extrude(skin, Vector(0, 0, -20))
    x, y, top = max((tuple(skin.position_at(0.5 + i / 9000, 0.5 + i / 9000)) for i in range(900)),
                    key=lambda p: p[2])  # fmt: skip
    assert lip.bounding_box().max.Z < 5 < top - 5
    edge = [(x - 10, y - 10), (x + 10, y - 10), (x + 10, y + 10), (x - 10, y + 10)]
    opening = Opening(name="trunk", source="test", outline=edge, free_down_to_mm=5)
    found = results(tmp_path, {"lip": ("body", lip)}, [opening])["B6"].findings[0]
    assert (found.status, found.parts) == ("not_met", ["lip"])
    assert found.at_mm[2] == pytest.approx(top, abs=0.5)


@cad
def test_a_tilted_ring_in_the_opening_is_met(tmp_path):
    from build123d import Location, Torus

    ring = Location((0, 0, 0), (239.6, 48.0, 179.2)) * Torus(311, 148)
    edge = [(-450, -450), (450, -450), (450, 450), (-450, 450)]
    opening = Opening(name="trunk", source="test", outline=edge, free_down_to_mm=438)
    found = results(tmp_path, {"ring": ("body", ring)}, [opening])["B6"].findings[0]
    assert (found.status, found.parts) == ("not_met", ["ring"])
    assert 438 < found.at_mm[2] <= 440.9


@cad
def test_a_pillar_has_no_hole_that_goes_through(tmp_path):
    def pillar(hole, both=True):
        inner = box((0, 120), (600, 602), (300, 1200))
        outer = box((0, 120), (640, 642), (300, 1200))
        joined = inner + outer + box((0, 5), (600, 642), (300, 1200))
        cut = box((60, 60 + hole), (590 if both else 630, 650), (700, 700 + hole))
        door = box((0, 200), (660, 700), (300, 1200))
        return {"pillar": ("body", joined - cut), "door": ("front-door", door)}

    edge = [(2, 302), (118, 302), (118, 1198), (2, 1198)]
    place = Pillar(name="left", source="test", outline=edge, across_mm=(590, 650), parts=["pillar"])
    found = results(tmp_path, pillar(12, both=False), [place])["B7"].findings[0]
    assert (found.status, found.value) == ("met", 0)  # A slot in the outer sheet only.
    found = results(tmp_path, pillar(12), [place])["B7"].findings[0]
    assert found.status == "not_met"
    # Lines 4 mm apart: two or three of them in each direction fit through 12 mm.
    lines = 29 * 224
    assert 100 * 4 / lines <= found.value * 1.001 and found.value <= 100 * 9 / lines * 1.001
    assert (found.at_mm[0], found.at_mm[2]) == (pytest.approx(66, abs=5), pytest.approx(706, abs=5))
    assert found.spacing_mm <= 4


@cad
def test_what_cannot_be_measured_is_named_and_the_rest_goes_on(tmp_path):
    whole = box((0, 100), (0, 100), (0, 100))
    made = subject(
        tmp_path, {"good": ("body", whole), "gone": ("frame", whole), "other": ("frame", whole)}
    )
    (tmp_path / "gone.brep").unlink()
    (tmp_path / "other.brep").write_text("changed", "utf-8")
    found = {r.rule_id: r for r in check_build(made, tmp_path).results}
    assert found["S6"].status == found["S5"].status == "not_checked"
    reasons = {f.parts[0]: f.reason for f in found["S6"].findings if f.status == "not_checked"}
    assert "cannot be read" in reasons["gone"]
    assert "not the one" in reasons["other"]
    assert found["B6"].findings[0].reason == "The build states no opening"
    assert found["B7"].findings[0].reason == "The build states no pillar"
    assert found["S1"].findings[0].reason == "The build states no seam"
    assert found["B8"].findings[0].reason == "The studio cannot check this yet"


@cad
def test_a_rule_of_the_data_folder_is_checked_like_a_public_one(tmp_path):
    book, rule = books.add_rule(
        Book(), "ai", decided_by="owner", text="Doors are one solid.", parts=["front-door"],
        check={"kind": "valid_solid"}, limits_basis="decided",
    )  # fmt: skip
    whole = box((0, 100), (0, 100), (0, 100))
    result = results(tmp_path, {"a": ("body", whole)}, book=book)[rule.rule_id]
    assert (result.status, result.proposed) == ("not_checked", True)
    assert "no part of this kind" in result.findings[0].reason
    result = results(tmp_path, {"a": ("front-door", whole)}, book=book)[rule.rule_id]
    assert result.status == "met"


def test_places_inside_a_line():
    places, spacing = grid(SQUARE, 20, 5)
    assert (len(places), spacing) == (25, 20)
    assert len(grid(SQUARE, 20, 15)[0]) == 9
    assert grid(SQUARE, 0.1, 0)[1] == pytest.approx(100 / 142, rel=0.01)  # Too many lines.
    corner = [(0, 0), (100, 0), (100, 50), (50, 50), (50, 100), (0, 100)]
    assert inside((25, 75), corner) and not inside((75, 75), corner)
    assert edge_distance((75, 75), corner) == pytest.approx(25)


def test_the_largest_hole_is_shown():
    small, large = [(0, 0)], [(50 + 4 * i, 50 + 4 * j) for i in range(3) for j in range(3)]
    assert biggest(small + large, 4) == (54, 54)
    assert biggest([], 4) is None


@pytest.mark.parametrize("file", ("/etc/passwd", "../part.brep", "C:\\part.brep", "a\\..\\b"))
def test_a_part_lies_below_the_folder_of_the_build(file):
    with pytest.raises(ValueError, match="below the folder"):
        SubjectPart(name="a", role="body", file=file, sha256="sha256:" + "0" * 64)


def test_names_are_clear():
    part = SubjectPart(name="a", role="body", file="a.brep", sha256="sha256:" + "0" * 64)
    place = Pillar(name="p", source="t", outline=SQUARE, across_mm=(0, 1), parts=["b"])
    with pytest.raises(ValueError, match="own name"):
        Subject(vehicle="v", parts=[part, part])
    with pytest.raises(ValueError, match="unknown part"):
        Subject(vehicle="v", parts=[part], places=[place])
    with pytest.raises(ValueError, match="lower to the higher"):
        Pillar(name="p", source="t", outline=SQUARE, across_mm=(1, 0), parts=["a"])


@cad
def test_parts_can_be_step_files(tmp_path):
    shapes = {
        "a": ("body", box((0, 100), (0, 100), (0, 100))),
        "b": ("frame", box((98, 200), (0, 100), (0, 100))),
    }
    made = subject(tmp_path, shapes, kind="step")
    found = {r.rule_id: r for r in check_build(made, tmp_path).results}
    assert found["S6"].status == "met"
    assert found["S5"].findings[0].value == pytest.approx(2 * 100 * 100)


def test_only_known_kinds_of_files_are_parts():
    with pytest.raises(ValueError, match="STEP"):
        SubjectPart(name="a", role="body", file="a.stl", sha256="sha256:" + "0" * 64)


def test_a_very_long_result_keeps_the_worst_and_counts_the_rest():
    def shared(value):
        status = "not_met" if value > 10 else "met"
        return Finding(status=status, parts=["a", "b"], value=value, unit="mm3", limit=10)

    unread = Finding(status="not_checked", reason="Its file cannot be read")
    many = [shared(1), unread, *(shared(11 + n) for n in range(MOST + 40))]
    found = shortened(many)
    assert [f.value for f in found[:2]] == [11 + MOST + 39, 11 + MOST + 38]
    assert [(f.status, f.reason.split()[0]) for f in found[MOST:]] == [
        ("not_met", "40"),
        ("not_checked", "1"),
        ("met", "1"),
    ]
    assert shortened(many[:MOST]) == many[:MOST]


def test_a_full_report_stays_small_enough_for_the_store():
    """500 parts, every public rule with as many findings as a rule can have."""
    names = [f"part-{n:03}-with-a-long-name-on-the-left" for n in range(500)]
    one = Finding(
        status="not_met", place=names[0], parts=names[:4], reason="x" * 200, value=1e6 / 3,
        unit="mm3", limit=10, at_mm=(1e4 / 3, 1e4 / 7, 1e4 / 9), spacing_mm=10 / 3,
    )  # fmt: skip
    parts = [CheckedPart(name=n, role="body", sha256="sha256:" + "0" * 64) for n in names]
    rules = books.present(Book())
    filled = {r.rule_id: shortened([one] * 5000) for r in rules}
    size = len(make_report("test-car", parts, rules, filled).model_dump_json().encode())
    assert size < 16 * 2**20


@cad
def test_many_parts_in_an_opening_do_not_lose_the_report(tmp_path):
    shapes = {
        f"box-{i:02}": ("panel", box((i * 25, i * 25 + 20), (0, 100), (0, 10 + i)))
        for i in range(40)
    }
    outline = [(0, 0), (1000, 0), (1000, 100), (0, 100)]
    place = Opening(name="trunk", source="test", outline=outline, free_down_to_mm=0)
    found = results(tmp_path, shapes, [place])
    (one,) = found["B6"].findings
    assert one.status == "not_met" and len(one.parts) == 32
    assert "box-39" in one.parts and "box-00" not in one.parts and "40 parts" in one.reason
    assert found["S6"].status == "met"


def test_a_result_that_does_not_fit_costs_only_its_own_rule():
    (one,) = read([{"status": "met"}, {"status": "not_met", "parts": ["a"] * 33}])
    assert one.status == "not_checked"


@cad
@pytest.mark.parametrize("across", [(700, 740), (600, 800), (600, 700), (740, 800)])
def test_a_line_that_starts_in_the_metal_does_not_go_through(tmp_path, across):
    shapes = {"body": ("body", box((0, 100), (680, 760), (0, 100)))}
    pillar = Pillar(name="b", source="test", outline=SQUARE, across_mm=across, parts=["body"])
    assert results(tmp_path, shapes, [pillar])["B7"].status == "met"
    beside = pillar.model_copy(update={"across_mm": (770, 800)})
    assert results(tmp_path, shapes, [beside])["B7"].findings[0].value == 100


@cad
def test_an_accepted_overlap_does_not_hide_a_new_one(tmp_path):
    def build(first, second):
        a = box((0, 1000), (0, 100), (0, 100))
        b = box((0, 1000), (100, 200), (0, 100)) + box((0, 100), (100 - first, 150), (0, 100))
        b += box((750, 850), (100 - second, 150), (0, 100))
        return {"a": ("body", a), "b": ("frame", b)}

    def wrong(shapes, book=None):
        found = check_build(subject(tmp_path, shapes), tmp_path, book)
        s5 = next(r for r in found.results if r.rule_id == "S5")
        return found, [f for f in s5.findings if f.status == "not_met"]

    report, (old,) = wrong(build(10, 0))
    assert old.value == pytest.approx(100000)
    book, _ = books.accept(
        Book(), "person", rule_id="S5", rule_version=1, vehicle="test-car", reason="Known",
        decided_by="owner", on=date(2026, 12, 24), deviation_id=uuid4(), **said(old, report.parts),
    )  # fmt: skip
    _, (smaller, new) = wrong(build(5, 4), book)
    assert smaller.value == pytest.approx(50000) and smaller.accepted
    assert new.value == pytest.approx(40000) and new.accepted is None
    assert new.at_mm == pytest.approx((800, 98, 50), abs=0.01)


def test_shared_pieces_are_put_together_by_place():
    row = [(10.0 + i, (i * 40.0, 0, 0)) for i in range(5)]  # Each lies near the next one only.
    assert by_place(row) == [(27.0, (160.0, 0, 0)), (23.0, (80.0, 0, 0)), (10.0, (0.0, 0, 0))]


@cad
def test_a_solid_that_is_inside_out_is_named(tmp_path):
    from build123d import Solid

    turned = Solid(box((0, 100), (0, 100), (0, 100)).solid().wrapped.Reversed())
    assert turned.volume < 0
    shapes = {"turned": ("body", turned), "b": ("frame", box((100, 200), (0, 100), (0, 100)))}
    found = results(tmp_path, shapes)
    assert [f.reason for f in found["S6"].findings if f.parts == ["turned"]] == [
        "The solid is inside out"
    ]
    assert found["S5"].status == "not_checked"


def test_a_door_does_not_close_a_pillar():
    parts = [
        SubjectPart(name=n, role=r, file=f"{n}.step", sha256="sha256:" + "0" * 64)
        for n, r in (("body", "body"), ("front-door-left", "front-door"))
    ]
    pillar = Pillar(name="b", source="test", outline=SQUARE, across_mm=(0, 9),
                    parts=["body", "front-door-left"])  # fmt: skip
    with pytest.raises(ValueError, match="without its door"):
        Subject(vehicle="test-car", parts=parts, places=[pillar])


GONE = MissingPart(name="body", role="body", reason="its solid was invalid")


@cad
def test_a_planned_part_that_is_missing_lets_no_rule_pass(tmp_path):
    from ves.buildrules.subject import Slope

    shapes = {
        "frame": ("frame", box((0, 100), (0, 100), (0, 100))),
        "door": ("front-door", box((0, 100), (200, 210), (0, 100))),
    }
    whole = subject(tmp_path, shapes)
    met = {r.rule_id for r in check_build(whole, tmp_path).results if r.status == "met"}
    assert met == {"S10", "S5", "S6"}
    places = [
        Opening(name="trunk", source="test", outline=SQUARE, free_down_to_mm=200),
        Pillar(name="post", source="test", outline=SQUARE, across_mm=(-10, 0), parts=["body"]),
        Slope(name="cowl", source="test", parts=["body"], lines=[((0, 0), (50, 0))]),
    ]
    gone = Subject(**(whole.model_dump() | {"missing": [GONE], "places": places}))
    report = check_build(gone, tmp_path)
    found = {r.rule_id: r for r in report.results}
    assert not [r.rule_id for r in report.results if r.status == "met"]
    assert found["S6"].status == "not_met"
    (fault,) = [f for f in found["S6"].findings if f.status == "not_met"]
    assert fault.parts == ["body"] and "its solid was invalid" in fault.reason
    for rule in ("S10", "S5", "B3", "B6", "B7"):
        assert found[rule].status == "not_checked"
        assert any("its solid was invalid" in (f.reason or "") for f in found[rule].findings), rule
    assert report.missing == [GONE] and [p.name for p in report.parts] == ["frame", "door"]


def test_a_build_names_each_planned_part_once():
    only = Subject(vehicle="test-car", parts=[], missing=[GONE])
    assert Subject.model_validate_json(only.model_dump_json()) == only
    for wrong in (
        {"missing": []},
        {"missing": [GONE, GONE]},
        {
            "parts": [
                {"name": "body", "role": "body", "file": "a.step", "sha256": "sha256:" + "0" * 64}
            ]
        },
    ):
        with pytest.raises(ValueError):
            Subject(**({"vehicle": "test-car", "parts": [], "missing": [GONE]} | wrong))


@cad
def test_a_build_of_which_nothing_is_left_has_a_report(tmp_path):
    report = check_build(Subject(vehicle="test-car", parts=[], missing=[GONE]), tmp_path)
    assert {r.rule_id for r in report.results if r.status == "not_met"} == {"S6"}
    assert not [r for r in report.results if r.status == "met"]


FAR = 5000


def nothing_there():
    """Each kind of place, stated where no part is."""
    ring = [(FAR, FAR), (FAR + 300, FAR), (FAR + 300, FAR + 300), (FAR, FAR + 300)]
    skin = {"minimum_mm": (FAR,) * 3, "maximum_mm": (FAR + 9,) * 3, "facing": (0, 0, 1)}
    skin |= {"within_degrees": 10, "expected_count": 1}
    said, two = {"source": "test"}, ["a", "b"]
    line = (FAR, FAR), (FAR + 100, FAR)
    down = {"cuts": [((FAR,) * 3, (1, 0, 0))], "down": (0, 0, -1)}
    return [
        Opening(name="opening", outline=ring, free_down_to_mm=0, **said),
        Pillar(name="pillar", outline=ring, across_mm=(0, 100), parts=["a"], **said),
        Edge(name="edge", parts=["a"], guide=line, toward=(1, 0), **said),
        Slope(name="slope", parts=["a"], lines=[line], **said),
        Ledge(name="ledge", parts=["a"], **down, **said),
        Joint(name="joint", parts=two, points=[(FAR,) * 3, (FAR + 50, FAR, FAR)], **said),
        Seam(name="seam", parts=two, skin=skin, depth_mm=0.4, **said),
    ]


@cad
@pytest.mark.parametrize("parts", [[], ["fender"]])
@pytest.mark.parametrize("stated", [False, True])
def test_no_kind_of_check_passes_with_nothing_to_look_at(tmp_path, parts, stated):
    """Nothing to look at is never a pass: no such part, no pair, no place, or nothing there.

    A new kind of check that is missing here fails the test, so nobody forgets it.
    """
    first = {r.check.kind: r.check for r in reversed(public_rules()) if r.check}
    assert set(CHECKS) <= set(first), "Each kind needs a rule to try it with"
    book, kind_of = Book(), {}
    for kind in CHECKS:
        rule = {"text": kind, "parts": parts, "check": first[kind], "limits_basis": "decided"}
        book, made = books.add_rule(book, "person", decided_by="owner", replaces=None, **rule)
        kind_of[made.rule_id] = kind
    # Too small for a line of S10, and nothing that S4, S5 or S6 could compare or measure.
    small = {"a": ("body", box((0, 8), (0, 8), (0, 8)))}
    if stated:
        small["b"] = ("frame", box((9, 17), (0, 8), (0, 8)))
    whole = subject(tmp_path, small)
    whole = Subject(**(whole.model_dump() | {"places": nothing_there() if stated else []}))
    report = check_build(whole, tmp_path, book)
    passed = {
        kind_of[r.rule_id] for r in report.results if r.rule_id in kind_of and r.status == "met"
    }
    # Without `parts` these two have looked: at one solid, and at the only pair.
    looked = {"valid_solid"} | ({"no_shared_volume"} if stated else set())
    assert passed == (set() if parts else looked)
    assert {r.rule_id for r in report.results} >= set(kind_of)


@cad
def test_an_opening_that_only_its_lid_covers_is_not_checked(tmp_path):
    ring = [(0, 0), (300, 0), (300, 300), (0, 300)]
    hole = Opening(name="trunk", source="test", outline=ring, free_down_to_mm=0)
    lid = {"lid": ("trunk-lid", box((0, 300), (0, 300), (100, 110)))}
    floor = {"floor": ("body", box((0, 300), (0, 300), (-20, -10)))}
    for shapes, status in ((lid, "not_checked"), (lid | floor, "met")):
        whole = subject(tmp_path, shapes)
        whole = Subject(**(whole.model_dump() | {"places": [hole]}))
        (found,) = [r for r in check_build(whole, tmp_path).results if r.rule_id == "B6"]
        assert found.status == status


@cad
def test_an_opening_beside_the_metal_of_a_part_is_not_checked(tmp_path):
    """The box of a plate with a hole covers the hole, its metal does not."""
    plate = box((0, 1000), (0, 1000), (0, 10)) - box((300, 700), (300, 700), (-5, 15))
    for low, high, status in ((350, 650, "not_checked"), (250, 650, "met")):
        ring = [(low, low), (high, low), (high, high), (low, high)]
        hole = Opening(name="trunk", source="test", outline=ring, free_down_to_mm=20)
        whole = subject(tmp_path, {"plate": ("body", plate)})
        whole = Subject(**(whole.model_dump() | {"places": [hole]}))
        (found,) = [r for r in check_build(whole, tmp_path).results if r.rule_id == "B6"]
        assert found.status == status
